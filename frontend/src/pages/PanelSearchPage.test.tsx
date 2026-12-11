import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { AnswerHit } from '@/api/types'
import { fakeBackend, jobsRoute, renderAt, type Call } from '@/test/helpers'

const TOKEN = 'signed-in-token'
const PASSWORD = 'dummy-password-123'

// Ordered as the server returns them: by relevance. The first has the LOWER AI score.
const HITS: AnswerHit[] = [
  {
    session_id: 's1',
    candidate_name: 'Dummy One',
    job_title: 'Data Engineer',
    role: 'data',
    position: 1,
    question: 'What is a LEFT JOIN?',
    topic: 'sql',
    snippet: 'I am <PERSON_1>. A LEFT JOIN keeps all left rows.',
    question_score: 2,
    scoring: false,
    needs_human_review: true,
  },
  {
    session_id: 's2',
    candidate_name: 'Dummy Two',
    job_title: 'Data Engineer',
    role: 'data',
    position: 2,
    question: 'How do joins handle NULLs?',
    topic: 'sql',
    snippet: 'Joins never match NULL to NULL.',
    question_score: 5,
    scoring: false,
    needs_human_review: false,
  },
]

function searchBackend(hits: AnswerHit[] = HITS): Call[] {
  return fakeBackend((call) => {
    const jobs = jobsRoute(call)
    if (jobs) return jobs
    if (call.url === '/api/panel/login') {
      return {
        body: {
          token: TOKEN,
          expires_at: '2026-12-09T18:00:00Z',
          panelist: { username: 'panel.asha', display_name: 'Asha (dummy)' },
        },
      }
    }
    if (call.url === '/api/search/answers') return { body: hits }
    if (call.url === '/api/sessions') return { body: [] }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

async function signIn() {
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), PASSWORD)
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('Panel answer search', () => {
  it('searches with the filters and lists answers in relevance order, with AI scores as notes', async () => {
    const calls = searchBackend()
    renderAt('/panel/search')
    await signIn()
    await userEvent.type(await screen.findByLabelText("Search candidates' answers"), 'left join')
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'data')
    await userEvent.click(screen.getByLabelText('Only answers that need review'))
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))

    expect(await screen.findByText('2 answers found')).toBeInTheDocument()
    const search = calls.find((c) => c.url === '/api/search/answers')
    expect(search?.method).toBe('POST') // the query stays out of URLs and access logs
    expect(search?.body).toEqual({ q: 'left join', role: 'data', req_id: null, needs_review: true })
    expect(search?.headers.Authorization).toBe(`Bearer ${TOKEN}`)

    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent('Dummy One') // kept in the server's relevance order
    expect(items[0]).toHaveTextContent('AI score: 2 / 5')
    expect(within(items[0]!).getByText('Needs review')).toBeInTheDocument()
    expect(within(items[0]!).getByRole('link', { name: 'Open report' })).toHaveAttribute('href', '/panel/s1')
    expect(items[1]).toHaveTextContent('AI score: 5 / 5')
    expect(screen.getByText(/not by AI score/)).toBeInTheDocument()
  })

  it('asks for search words before calling the server, and says when nothing matches', async () => {
    const calls = searchBackend([])
    renderAt('/panel/search')
    await signIn()
    await userEvent.click(await screen.findByRole('button', { name: 'Search' }))
    expect(screen.getByText(/Type what you are looking for/)).toBeInTheDocument()
    expect(calls.some((c) => c.url.startsWith('/api/search/answers'))).toBe(false)

    await userEvent.type(screen.getByLabelText("Search candidates' answers"), 'kafka')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByText('No answers match. Try other words or fewer filters.')).toBeInTheDocument()
  })

  it('shows "being scored" for an answer the AI has not finished', async () => {
    searchBackend([{ ...HITS[0]!, scoring: true, question_score: null, needs_human_review: false }])
    renderAt('/panel/search')
    await signIn()
    await userEvent.type(await screen.findByLabelText("Search candidates' answers"), 'join')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByText('being scored')).toBeInTheDocument()
  })

  it('is linked from the sessions list', async () => {
    searchBackend()
    renderAt('/panel')
    await signIn()
    expect(await screen.findByRole('link', { name: 'Search answers' })).toHaveAttribute('href', '/panel/search')
  })
})
