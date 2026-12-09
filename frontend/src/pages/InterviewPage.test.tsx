import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { fakeBackend, renderAt, type Call } from '@/test/helpers'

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
  it('shows the question and its position, with no score anywhere', async () => {
    interviewBackend()
    renderAt('/interview/s1')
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
    renderAt('/interview/s1')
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
    renderAt('/interview/s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: '   ' } })
    expect(screen.getByRole('button', { name: 'Submit answer' })).toBeDisabled()
  })

  it('shows the thank-you screen when the round is complete', async () => {
    interviewBackend()
    renderAt('/interview/s1')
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
    renderAt('/interview/s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer.' } })
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    await waitFor(() => expect(screen.getByRole('heading', { name: Q2.question })).toBeInTheDocument())
    expect(screen.getByText(/already answered/i)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('offers a retry, not a resubmit, when the answer saved but the next question failed', async () => {
    let nextCalls = 0
    const calls = fakeBackend((call) => {
      if (call.url === '/api/sessions/s1') return { body: SESSION }
      if (call.url === '/api/sessions/s1/next') {
        nextCalls += 1
        if (nextCalls === 2) return { status: 500, body: { error: 'internal_error', message: 'boom' } }
        return { body: { done: false, question: nextCalls === 1 ? Q1 : Q2 } }
      }
      return { body: { received: true, position: 1, session_complete: false } }
    })
    renderAt('/interview/s1')
    await screen.findByRole('heading', { name: Q1.question })
    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'An answer.' } })
    await userEvent.click(screen.getByRole('button', { name: 'Submit answer' }))
    expect(await screen.findByText(/answer was saved, but the next question/i)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Load the next question' }))
    expect(await screen.findByRole('heading', { name: Q2.question })).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })
})
