import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { SessionReport } from '@/api/types'
import { DUMMY_CANDIDATE, fakeBackend, renderAt } from '@/test/helpers'
import { PANEL_BANNER, REFRESH_MS } from './ReportPage'

const TOKEN = 'signed-in-token'
const PASSWORD = 'dummy-password-123'

const REPORT: SessionReport = {
  session_id: 's1',
  role: 'data',
  status: 'completed',
  created_at: '2026-12-09T10:00:00Z',
  notice: 'AI-assisted first-round notes.',
  candidate: {
    ...DUMMY_CANDIDATE,
    req_id: 'REQ-1003',
    job_title: 'Data Engineer',
    cv: { filename: 'dummy-cv.pdf', kind: 'pdf', size: 86_016 },
  },
  summary: {
    questions_planned: 1,
    questions_answered: 1,
    questions_scoring: 0,
    accepted_items: 1,
    flagged_items: 1,
    questions_needing_review: 1,
    mean_question_score: null,
    human_scored_items: 0,
  },
  questions: [
    {
      position: 1,
      qid: 'data-sql-001',
      question: 'What is a LEFT JOIN?',
      topic: 'sql',
      difficulty: 2,
      answered: true,
      scoring: false,
      masked_answer: 'I am <PERSON_1>. A LEFT JOIN keeps all left rows.',
      items: [
        {
          rubric_id: 'data-sql-001-r1',
          criterion: 'Explains which rows are kept',
          score: 4,
          evidence_quotes: ['keeps all left rows'],
          rationale: 'Clear.',
          status: 'accepted',
          accepted: true,
        },
        {
          rubric_id: 'data-sql-001-r2',
          criterion: 'Mentions NULLs for missing matches',
          score: 3,
          evidence_quotes: ['fills missing values with null'],
          rationale: '',
          status: 'quote_not_found',
          accepted: false,
        },
      ],
      accepted_items: 1,
      flagged_items: 1,
      question_score: null,
      needs_human_review: true,
      review_reason: '1 rubric item(s) flagged by the grounding check',
      human_scores: [
        { rubric_id: 'data-sql-001-r1', panelist: 'Ben (dummy)', score: 2, mine: false },
      ],
    },
  ],
}

/** Fake panel backend. `expireAfterLogin` makes every panel call answer 401 (session ended). */
/** The same report while question 1 is still being scored in the background. */
const SCORING_REPORT: SessionReport = {
  ...REPORT,
  summary: { ...REPORT.summary, questions_scoring: 1, accepted_items: 0, flagged_items: 0, questions_needing_review: 0 },
  questions: REPORT.questions.map((q) => ({ ...q, scoring: true, items: [], accepted_items: 0, flagged_items: 0, needs_human_review: false, review_reason: null, human_scores: [] })),
}

function panelBackend(
  options: { expireAfterLogin?: boolean; cvMissing?: boolean; noCv?: boolean; scoringFirst?: boolean; failedPolls?: number; holdSave?: Promise<void>; retryable?: boolean } = {},
) {
  let reportCalls = 0
  return fakeBackend(async (call) => {
    if (call.url === '/api/panel/login') {
      const body = call.body as { username: string; password: string }
      if (body.password !== PASSWORD) {
        return { status: 401, body: { error: 'login_failed', message: 'username or password is incorrect' } }
      }
      return {
        body: {
          token: TOKEN,
          expires_at: '2026-12-09T18:00:00Z',
          panelist: { username: body.username, display_name: 'Asha (dummy)' },
        },
      }
    }
    if (options.expireAfterLogin || call.headers.Authorization !== `Bearer ${TOKEN}`) {
      return { status: 401, body: { error: 'panel_auth_required', message: 'sign in first' } }
    }
    if (call.url === '/api/sessions' && call.method === 'GET') return { body: [] }
    if (call.url === '/api/sessions/s1/turns/1/retry') return { status: 202, body: { attempt: 1 } }
    if (call.url === '/api/sessions/s1/report') {
      reportCalls += 1
      if (options.retryable && reportCalls === 1) {
        return { body: { ...REPORT, questions: REPORT.questions.map(q => ({
          ...q, retry_version: 0, human_scores: [], review_reason: 'scoring unavailable',
        })) } }
      }
      if (options.scoringFirst && reportCalls === 1) return { body: SCORING_REPORT }
      if (reportCalls <= 1 + (options.failedPolls ?? 0) && options.scoringFirst) {
        return { status: 503, body: { error: 'busy', message: 'Server busy' } }
      }
      return { body: options.noCv ? { ...REPORT, candidate: { ...REPORT.candidate, cv: null } } : REPORT }
    }
    if (call.url === '/api/sessions/s1/cv') {
      if (options.cvMissing) return { status: 404, body: { error: 'cv_not_found', message: 'no CV for this session' } }
      return { raw: '%PDF-1.4 dummy' }
    }
    if (call.url === '/api/sessions/s1/human-scores') {
      await options.holdSave
      const body = call.body as { scores: Array<{ rubric_id: string; score: number }> }
      const first = body.scores[0]!
      return { body: { human_scores: { [first.rubric_id]: first.score } } }
    }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

async function signIn(password: string) {
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), password)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('Panel report', () => {
  it('asks for a sign-in and rejects a wrong password', async () => {
    panelBackend()
    renderAt('/panel/s1')
    await signIn('wrong-password')
    expect(await screen.findByRole('alert')).toHaveTextContent('That username or password is not correct.')
    expect(screen.queryByText(PANEL_BANNER)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toHaveValue('') // never kept after a failure
  })

  it('shows who is signed in, and returns to sign-in when the session has ended', async () => {
    panelBackend({ expireAfterLogin: true })
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    expect(await screen.findByText('Your session has ended. Sign in again.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it("shows other panelists' scores read-only next to your own input", async () => {
    panelBackend()
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    await screen.findByText(PANEL_BANNER)
    // The form is gone; focus moved into the panel page instead of falling to <body>.
    expect(screen.getByRole('main')).toContainElement(document.activeElement as HTMLElement)
    expect(screen.getByText(/signed in as/i)).toHaveTextContent('Asha (dummy)')
    expect(screen.getByRole('region', { name: 'Candidate' })).toHaveTextContent('Dummyfirst Dummylast')
    expect(screen.getByText('Other panelists')).toBeInTheDocument()
    expect(screen.getByText('Ben (dummy)')).toBeInTheDocument()
    expect(screen.getAllByLabelText('Your score')[0]).toHaveValue(null) // Ben's 2 is not yours
  })

  it('shows the banner, the masked answer with accepted quotes marked, and flags', async () => {
    panelBackend()
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    expect(await screen.findByText(PANEL_BANNER)).toBeInTheDocument()
    const marks = document.querySelectorAll('mark')
    expect([...marks].map((m) => m.textContent)).toEqual(['keeps all left rows'])
    expect(screen.getByText('<PERSON_1>')).toHaveClass('font-mono')
    expect(screen.getByText('Quote not found')).toBeInTheDocument()
    const rejected = screen.getByText('AI score not accepted')
    expect(rejected.closest('details')).not.toHaveAttribute('open')
    expect(screen.queryByText('AI score: 3 / 5')).toBeNull()
    fireEvent.click(rejected)
    expect(rejected.closest('details')).toHaveAttribute('open')
    expect(screen.getByText(/Model proposed 3/)).toBeVisible()
    expect(screen.getByText(/needs human review/i)).toBeInTheDocument()
  })

  it('lets a reviewer save independently before revealing AI and peer notes', async () => {
    panelBackend()
    renderAt('/panel/s1?review=first')
    await signIn(PASSWORD)
    const reveal = await screen.findByRole('button', { name: 'Reveal full report' })
    expect(screen.getByText('Explains which rows are kept')).toBeInTheDocument()
    expect(document.querySelector('mark')).toBeNull()
    expect(screen.queryByText(/AI question score|AI note:|Other panelists|Flagged items|Quote not found/i)).toBeNull()
    const first = screen.getAllByLabelText('Your score')[0]!
    fireEvent.change(first, { target: { value: '0' } })
    fireEvent.blur(first)
    await screen.findByText(/Your scores · 1 of 2/)
    fireEvent.click(reveal)
    expect(screen.getByText('Other panelists')).toBeInTheDocument()
    expect(screen.getByText('Quote not found')).toBeInTheDocument()
    expect(screen.getAllByLabelText('Your score')[0]).toHaveValue(0)
  })

  it("saves the panel member's own score when the field loses focus", async () => {
    const calls = panelBackend()
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    await screen.findByText(PANEL_BANNER)
    const inputs = screen.getAllByLabelText('Your score')
    expect(inputs).toHaveLength(2)
    fireEvent.change(inputs[0]!, { target: { value: '3' } })
    fireEvent.blur(inputs[0]!)
    await waitFor(() => expect(screen.getByText('Saved')).toBeInTheDocument())
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.body).toEqual({ scores: [{ rubric_id: 'data-sql-001-r1', score: 3 }] })
    expect(put?.headers.Authorization).toBe(`Bearer ${TOKEN}`)
    const stats = screen.getByText('Items scored by the panel').closest('div')!
    expect(within(stats).getByText('1')).toBeInTheDocument()
  })

  it('offers a failed job retry only in full review and reloads its result', async () => {
    const calls = panelBackend({ retryable: true })
    renderAt('/panel/s1?review=first')
    await signIn(PASSWORD)
    const reveal = await screen.findByRole('button', { name: 'Reveal full report' })
    expect(screen.queryByText('Retry AI scoring')).toBeNull()
    await userEvent.click(reveal)
    await userEvent.click(await screen.findByRole('button', { name: 'Retry AI scoring' }))
    await screen.findByText('Other panelists')
    const retry = calls.filter(c => c.url.endsWith('/retry'))
    expect(retry).toHaveLength(1)
    expect(retry[0]?.body).toEqual({ version: 0 })
    expect(screen.queryByText('Retry AI scoring')).toBeNull()
  })

  it('does not show a stale save confirmation next to an unsaved edit', async () => {
    let release!: () => void
    panelBackend({ holdSave: new Promise<void>(resolve => { release = resolve }) })
    renderAt('/panel/s1?review=first')
    await signIn(PASSWORD)
    const input = (await screen.findAllByLabelText('Your score'))[0]!
    fireEvent.change(input, { target: { value: '2' } })
    fireEvent.blur(input)
    await screen.findByText(/Saving/)
    fireEvent.change(input, { target: { value: '4' } })
    release()
    await screen.findByText(/Your scores · 1 of 2/)
    expect(input).toHaveValue(4)
    expect(screen.queryByText('Saved')).toBeNull()
    fireEvent.blur(input)
    await screen.findByText('Saved')
  })

  it('signing out waits for a score that is still saving, then ends the sign-in', async () => {
    let release!: () => void
    const held = new Promise<void>((resolve) => (release = resolve))
    const order: string[] = []
    fakeBackend(async (call) => {
      if (call.url === '/api/panel/login') {
        return {
          body: {
            token: TOKEN,
            expires_at: '2026-12-09T18:00:00Z',
            panelist: { username: 'panel.asha', display_name: 'Asha (dummy)' },
          },
        }
      }
      if (call.url === '/api/sessions/s1/report') return { body: REPORT }
      if (call.method === 'PUT') {
        await held // the save is slow
        order.push('save')
        return { body: { human_scores: { 'data-sql-001-r1': 4 } } }
      }
      if (call.url === '/api/panel/logout') {
        order.push('logout')
        return { status: 204, body: null }
      }
      return { status: 404, body: { error: 'not_found', message: 'nope' } }
    })
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    await screen.findByText(PANEL_BANNER)
    const input = screen.getAllByLabelText('Your score')[0]!
    fireEvent.change(input, { target: { value: '4' } })
    fireEvent.blur(input)
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    release()
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    await waitFor(() => expect(order).toEqual(['save', 'logout']))
    expect(screen.queryByText(/session has ended/i)).not.toBeInTheDocument()
  })

  it('says when answers are still being scored, then updates by itself', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true }) // fake clock that still moves with real time
    try {
      panelBackend({ scoringFirst: true })
      renderAt('/panel/s1')
      await signIn(PASSWORD)
      expect(await screen.findByText(/1 answer is still being scored by the AI/)).toBeInTheDocument()
      expect(screen.getByText('being scored by the AI')).toBeInTheDocument()
      expect(screen.queryByText('Explains which rows are kept')).not.toBeInTheDocument()

      await vi.advanceTimersByTimeAsync(REFRESH_MS)
      expect(await screen.findByText('Explains which rows are kept')).toBeInTheDocument()
      expect(screen.queryByText(/still being scored/)).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it.each([1, 4])('recovers after %i failed report polls with bounded retries', async (failedPolls) => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const calls = panelBackend({ scoringFirst: true, failedPolls })
      renderAt('/panel/s1')
      await signIn(PASSWORD)
      await screen.findByText(/1 answer is still being scored by the AI/)
      for (let i = 0; i < failedPolls; i++) {
        await vi.advanceTimersByTimeAsync(REFRESH_MS)
        expect(await screen.findByRole('alert')).toHaveTextContent('Server busy')
      }
      if (failedPolls === 4) {
        const reload = await screen.findByRole('button', { name: 'Reload report' })
        await vi.advanceTimersByTimeAsync(REFRESH_MS * 2)
        expect(calls.filter((call) => call.url.endsWith('/report'))).toHaveLength(5)
        fireEvent.click(reload)
      } else {
        await vi.advanceTimersByTimeAsync(REFRESH_MS)
      }
      expect(await screen.findByText('Explains which rows are kept')).toBeInTheDocument()
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('downloads the CV with the sign-in token, under its own file name', async () => {
    const calls = panelBackend()
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:dummy')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    let saved: { href: string; download: string } | null = null
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved = { href: this.href, download: this.download }
    })
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    expect(await screen.findByText(/dummy-cv\.pdf/)).toHaveTextContent('dummy-cv.pdf (84 KB)')
    await userEvent.click(screen.getByRole('button', { name: 'Download CV' }))
    await waitFor(() => expect(saved).toEqual({ href: 'blob:dummy', download: 'dummy-cv.pdf' }))
    const blob = createUrl.mock.calls[0]?.[0] as Blob
    expect(await blob.text()).toBe('%PDF-1.4 dummy') // the bytes, not a JSON string
    const download = calls.find((c) => c.url === '/api/sessions/s1/cv')
    expect(download?.headers.Authorization).toBe(`Bearer ${TOKEN}`)
  })

  it('says so when the CV cannot be downloaded', async () => {
    panelBackend({ cvMissing: true })
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    await userEvent.click(await screen.findByRole('button', { name: 'Download CV' }))
    expect(await screen.findByText('no CV for this session')).toHaveAttribute('role', 'alert')
  })

  it('shows "Not uploaded" for a session started before CV upload', async () => {
    panelBackend({ noCv: true })
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    expect(await screen.findByText('Not uploaded')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Download CV' })).not.toBeInTheDocument()
  })

  it('rejects an out-of-range score without calling the server', async () => {
    const calls = panelBackend()
    renderAt('/panel/s1')
    await signIn(PASSWORD)
    await screen.findByText(PANEL_BANNER)
    const input = screen.getAllByLabelText('Your score')[0]!
    fireEvent.change(input, { target: { value: '7' } })
    fireEvent.blur(input)
    expect(await screen.findByText('Use a whole number from 0 to 5.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })
})
