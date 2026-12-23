import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { fakeBackend, renderAt, renderInterview, type Call } from '@/test/helpers'

const SESSION = { session_id: 's1', role: 'data', num_questions: 2, status: 'active' }
const Q1 = { position: 1, total: 2, qid: 'data-sql-001', question: 'What is a LEFT JOIN?', topic: 'sql', difficulty: 2 }
const Q2 = { ...Q1, position: 2, qid: 'data-sql-002', question: 'What is an index?' }

/** A small fake interview backend: answering Q1 moves on to Q2, answering Q2 completes it. */
function interviewBackend(options: { holdAnswers?: Promise<void> } = {}) {
  let current = Q1
  return fakeBackend(async (call: Call) => {
    if (call.url === '/api/sessions/s1') return { body: SESSION }
    if (call.url === '/api/sessions/s1/next') return { body: { done: false, question: current } }
    if (call.url === '/api/sessions/s1/answers') {
      await options.holdAnswers
      const done = current === Q2
      current = Q2
      // Even if a buggy backend sent extra fields, the screen must not show them.
      return { body: { received: true, position: 1, session_complete: done, score: 4.5 } }
    }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

describe('InterviewPage', () => {
  it('requests a reload warning only while an answer is unsaved', async () => {
    interviewBackend()
    renderInterview('s1')
    const field = await screen.findByLabelText('Your answer')
    const canLeave = () => window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
    expect(canLeave()).toBe(true)
    fireEvent.change(field, { target: { value: 'My draft' } })
    expect(canLeave()).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    await screen.findByRole('heading', { name: Q2.question })
    expect(canLeave()).toBe(true)
  })

  it('shows the question and its position, with no score anywhere', async () => {
    interviewBackend()
    renderInterview('s1')
    expect(await screen.findByRole('heading', { name: Q1.question })).toBeInTheDocument()
    expect(screen.getByText(/question 1 of 2/i)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Your answer'), 'Keeps all rows from the left table.')
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    expect(await screen.findByRole('heading', { name: Q2.question })).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/score|rubric|4\.5/i)
  })

  it('sends one request when the answer is submitted twice quickly', async () => {
    let release!: () => void
    const holdAnswers = new Promise<void>((resolve) => (release = resolve))
    const calls = interviewBackend({ holdAnswers })
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'My answer here.' } })
    const form = screen.getByRole('button', { name: 'Submit answer' }).closest('form')!
    fireEvent.submit(form)
    fireEvent.submit(form) // a double click in the same frame
    release()
    await screen.findByRole('heading', { name: Q2.question })
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })

  it('blocks an empty or whitespace-only answer', async () => {
    interviewBackend()
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: '   ' } })
    expect(screen.getByRole('button', { name: 'Submit answer' })).toBeDisabled()
  })

  it('shows the thank-you screen when the round is complete', async () => {
    interviewBackend()
    renderInterview('s1')
    for (const q of [Q1, Q2]) {
      await screen.findByRole('heading', { name: q.question })
      fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer.' } })
      await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    }
    expect(await screen.findByRole('heading', { name: /thank you/i })).toBeInTheDocument()
  })

  it('moves on calmly when the question was already answered (409)', async () => {
    let asked = 0
    fakeBackend((call) => {
      if (call.url === '/api/sessions/s1') return { body: SESSION }
      if (call.url === '/api/sessions/s1/next') {
        asked += 1
        return { body: { done: false, question: asked === 1 ? Q1 : Q2 } }
      }
      return { status: 409, body: { error: 'answer_mismatch', message: 'not the open question' } }
    })
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer.' } })
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: Q2.question })).toBeInTheDocument())
    expect(screen.getByText(/already answered/i)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('offers a retry, not a resubmit, when the answer saved but the next question failed', async () => {
    let nextCalls = 0
    let release!: () => void
    const pending = new Promise<void>((resolve) => { release = resolve })
    const calls = fakeBackend(async (call) => {
      if (call.url === '/api/sessions/s1') return { body: SESSION }
      if (call.url === '/api/sessions/s1/next') {
        nextCalls += 1
        if (nextCalls === 2) return { status: 500, body: { error: 'internal_error', message: 'boom' } }
        if (nextCalls > 2) await pending
        return { body: { done: false, question: nextCalls === 1 ? Q1 : Q2 } }
      }
      return { body: { received: true, position: 1, session_complete: false } }
    })
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer.' } })
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    expect(await screen.findByText(/answer was saved, but the next question/i)).toBeInTheDocument()
    const retry = screen.getByRole('button', { name: 'Load the next question' })
    await userEvent.dblClick(retry)
    expect(retry).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByText(/Loading the next question/)).toBeInTheDocument()
    expect(nextCalls).toBe(3)
    release()
    expect(await screen.findByRole('heading', { name: Q2.question })).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })

  it('announces the wait and keeps focus on the button while the answer is being saved', async () => {
    let release!: () => void
    const holdAnswers = new Promise<void>((resolve) => (release = resolve))
    interviewBackend({ holdAnswers })
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    await userEvent.type(screen.getByLabelText('Your answer'), 'Keeps all rows from the left table.')
    const button = screen.getByRole('button', { name: 'Submit answer' })
    await userEvent.click(button)
    expect(await screen.findByText('Saving your answer…')).toBeInTheDocument()
    const busy = screen.getByRole('button', { name: 'Submitting…' })
    expect(busy).toBeEnabled() // aria-disabled, not disabled: focus stays here
    expect(busy).toHaveAttribute('aria-disabled', 'true')
    expect(busy).toHaveFocus()
    release()
    expect(await screen.findByRole('heading', { name: Q2.question })).toBeInTheDocument()
    expect(screen.queryByText('Saving your answer…')).not.toBeInTheDocument()
  })

  it('offers a retry when a 409 is followed by a failed reload of the question', async () => {
    let nextCalls = 0
    fakeBackend((call: Call) => {
      if (call.url === '/api/sessions/s1') return { body: SESSION }
      if (call.url === '/api/sessions/s1/next') {
        nextCalls += 1
        if (nextCalls === 2) return { status: 503, body: { error: 'index_not_built', message: 'down' } }
        return { body: { done: false, question: nextCalls === 1 ? Q1 : Q2 } }
      }
      return { status: 409, body: { error: 'answer_mismatch', message: 'not the open question' } }
    })
    renderInterview('s1')
    await screen.findByRole('heading', { name: Q1.question })
    await userEvent.type(screen.getByLabelText('Your answer'), 'An answer.')
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Load the next question' }))
    expect(await screen.findByRole('heading', { name: Q2.question })).toBeInTheDocument()
  })

  it('lets the candidate try again when the interview fails to load', async () => {
    let fail = true
    fakeBackend((call: Call) => {
      if (fail) return { status: 503, body: { error: 'index_not_built', message: 'The index is not built.' } }
      if (call.url === '/api/sessions/s1') return { body: SESSION }
      return { body: { done: false, question: Q1 } }
    })
    renderInterview('s1')
    expect(await screen.findByText('The index is not built.')).toBeInTheDocument()
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { name: Q1.question })).toBeInTheDocument()
  })

  it('sends the candidate token on every interview request', async () => {
    const calls = interviewBackend()
    renderInterview('s1', 'tok-123')
    await screen.findByRole('heading', { name: Q1.question })
    await userEvent.type(screen.getByLabelText('Your answer'), 'Keeps all rows from the left table.')
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    await screen.findByRole('heading', { name: Q2.question })
    expect(calls.length).toBeGreaterThanOrEqual(4)
    for (const call of calls) expect(call.headers.Authorization).toBe('Bearer tok-123')
  })

  it('explains, without any request, when this tab has no token (e.g. after a reload)', async () => {
    const calls = interviewBackend()
    renderAt('/interview/s1') // the real routes: nothing was started in this tab
    expect(await screen.findByRole('heading', { name: 'This interview cannot be opened here' })).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })

  it('shows the same explanation, focused and without "Try again", when the server refuses the token', async () => {
    fakeBackend(async () => ({ status: 404, body: { error: 'session_not_found', message: 'No such session.' } }))
    renderInterview('s1', 'expired-token')
    const heading = await screen.findByRole('heading', { name: 'This interview cannot be opened here' })
    await waitFor(() => expect(heading).toHaveFocus())
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to open positions' })).toHaveAttribute('href', '/')
  })

  it('does not take a property of every object for a token', async () => {
    const calls = interviewBackend()
    renderAt('/interview/constructor')
    expect(await screen.findByRole('heading', { name: 'This interview cannot be opened here' })).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })
})
