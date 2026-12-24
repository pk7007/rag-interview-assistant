import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { CandidatePage, CandidateRow } from '@/api/types'
import { DUMMY_JOBS, fakeBackend, jobsRoute, renderAt, type Call } from '@/test/helpers'
import { SORT_NOTICE } from './PanelCandidatesPage'

const TOKEN = 'signed-in-token'
const PASSWORD = 'dummy-password-123'

function row(over: Partial<CandidateRow>): CandidateRow {
  return {
    session_id: 's1', candidate_name: 'Dummy One', experience: '1-3 years', status: 'completed',
    created_at: '2026-12-20T09:00:00Z', num_questions: 2, questions_answered: 2, questions_scoring: 0,
    questions_needing_review: 0, shortlisted: false, jd_score: 4, jd_scored: 1, jd_total: 2,
    jd_complete: true, jd_note: null, panel_score: null, panel_items: 0, panelists: 0, listed_after: false,
    requirements: [
      { requirement: 'Write and tune SQL', state: 'scored', question: 'How do NULLs behave?', score: 4 },
      { requirement: 'Work with analysts', state: 'not_tested', question: null, score: null },
    ],
    ...over,
  }
}

const PAGE: CandidatePage = {
  req_id: 'REQ-1003', job_title: 'Data Engineer', requirements: ['Write and tune SQL', 'Work with analysts'],
  sort: 'jd_performance', direction: 'desc', total: 2, page: 1, page_size: 25, sorted_count: 1,
  rows: [
    row({}),
    row({
      session_id: 's2', candidate_name: 'Dummy Two', jd_score: null, jd_scored: 0, jd_complete: false,
      jd_note: '1 needs human review', questions_needing_review: 1, listed_after: true,
      requirements: [
        { requirement: 'Write and tune SQL', state: 'flagged', question: 'How do NULLs behave?', score: null },
        { requirement: 'Work with analysts', state: 'not_tested', question: null, score: null },
      ],
    }),
  ],
}

function backend(page: CandidatePage = PAGE): Call[] {
  return fakeBackend((call) => {
    const jobs = jobsRoute(call)
    if (jobs) return jobs
    if (call.url === '/api/panel/login') {
      return { body: { token: TOKEN, expires_at: '2026-12-09T18:00:00Z', panelist: { username: 'panel.asha', display_name: 'Asha (dummy)' } } }
    }
    if (call.url === '/api/discovery/jobs') return { body: DUMMY_JOBS }
    if (call.url.startsWith('/api/candidates?')) return { body: page }
    if (call.url.startsWith('/api/shortlist/')) return { body: { selected: true } }
    if (call.url === '/api/sessions') return { body: [] }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

async function signIn() {
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), PASSWORD)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

function lastQuery(calls: Call[]): URLSearchParams {
  const url = calls.filter((c) => c.url.startsWith('/api/candidates?')).at(-1)?.url ?? ''
  return new URLSearchParams(url.split('?')[1])
}

describe('Panel candidate list', () => {
  it('loads the first assigned position sorted by JD performance, incomplete candidates after', async () => {
    const calls = backend()
    renderAt('/panel/candidates')
    await signIn()

    expect(await screen.findByText('2 candidates · page 1 of 1')).toBeInTheDocument()
    expect(screen.getByText(SORT_NOTICE)).toBeInTheDocument()
    const query = lastQuery(calls)
    expect(Object.fromEntries(query)).toEqual({ req_id: 'REQ-1003', sort: 'jd_performance', direction: 'desc', page: '1' })
    expect(calls.find((c) => c.url.startsWith('/api/candidates?'))?.headers.Authorization).toBe(`Bearer ${TOKEN}`)

    const sorted = screen.getByRole('list', { name: 'Candidates in sorted order' })
    expect(within(sorted).getByText('Dummy One')).toBeInTheDocument()
    expect(sorted).toHaveTextContent('4 / 5 · 1 of 2 requirements scored')
    const after = screen.getByRole('list', { name: 'JD performance incomplete' })
    expect(after).toHaveTextContent('Dummy Two')
    expect(after).toHaveTextContent('Incomplete: 1 needs human review')
    expect(after).toHaveTextContent('1 answer to review')
    expect(within(after).getByRole('link', { name: 'Open report for Dummy Two' })).toHaveAttribute('href', '/panel/s2')
  })

  it('shows each requirement with its matched question and why it is not counted', async () => {
    backend()
    renderAt('/panel/candidates')
    await signIn()
    const after = await screen.findByRole('list', { name: 'JD performance incomplete' })
    await userEvent.click(within(after).getByText('Requirement breakdown'))
    expect(after).toHaveTextContent('Write and tune SQL · needs human review, not counted')
    expect(after).toHaveTextContent('Matched question: How do NULLs behave?')
    expect(after).toHaveTextContent('Work with analysts · not tested by any question asked')
  })

  it('sends the chosen sort, order and review filter, and resets the order for a new sort', async () => {
    const calls = backend()
    renderAt('/panel/candidates')
    await signIn()
    await screen.findByText('2 candidates · page 1 of 1')
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'name')
    expect(screen.getByLabelText('Order')).toHaveValue('asc')
    await userEvent.selectOptions(screen.getByLabelText('Order'), 'desc')
    await userEvent.click(screen.getByLabelText('Only candidates with answers to review'))
    await userEvent.selectOptions(screen.getByLabelText('Position'), 'REQ-1005')
    expect(Object.fromEntries(lastQuery(calls))).toEqual({
      req_id: 'REQ-1005', sort: 'name', direction: 'desc', page: '1', needs_review: 'true',
    })
  })

  it('toggles the panelist\'s own shortlist mark', async () => {
    const calls = backend()
    renderAt('/panel/candidates')
    await signIn()
    const button = (await screen.findAllByRole('button', { name: 'Add to my shortlist' }))[0]!
    expect(button).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(button)
    expect(await screen.findByRole('button', { name: 'On my shortlist' })).toHaveAttribute('aria-pressed', 'true')
    const put = calls.find((c) => c.url === '/api/shortlist/s1')
    expect(put?.method).toBe('PUT')
    expect(put?.body).toEqual({ selected: true })
  })

  it('gives every row the same look: no rank numbers or score colours on the top rows', async () => {
    backend()
    renderAt('/panel/candidates')
    await signIn()
    const sorted = await screen.findByRole('list', { name: 'Candidates in sorted order' })
    const top = within(sorted).getAllByRole('listitem')[0]!
    expect(top.className).not.toMatch(/accepted|review|error/)
    expect(top).not.toHaveTextContent(/#1|\brank|\btop\b|recommend/i)
  })

  it('redirects the old answer search address here', async () => {
    backend()
    renderAt('/panel/search')
    await signIn()
    expect(await screen.findByRole('heading', { name: 'Candidates' })).toBeInTheDocument()
  })

  it('is linked from the sessions list', async () => {
    backend()
    renderAt('/panel')
    await signIn()
    expect(await screen.findByRole('link', { name: 'Sort candidates' })).toHaveAttribute('href', '/panel/candidates')
  })
})
