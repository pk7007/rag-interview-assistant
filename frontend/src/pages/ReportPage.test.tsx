import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { SessionReport } from '@/api/types'
import { fakeBackend, renderAt } from '@/test/helpers'
import { PANEL_BANNER } from './ReportPage'

const TOKEN = 'panel-secret'

const REPORT: SessionReport = {
  session_id: 's1',
  role: 'data',
  status: 'completed',
  created_at: '2026-12-09T10:00:00Z',
  notice: 'AI-assisted first-round notes.',
  summary: {
    questions_planned: 1,
    questions_answered: 1,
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
      human_scores: {},
    },
  ],
}

function panelBackend() {
  return fakeBackend((call) => {
    if (call.headers['X-Panel-Token'] !== TOKEN) {
      return { status: 401, body: { error: 'panel_auth_required', message: 'token required' } }
    }
    if (call.url === '/api/sessions' && call.method === 'GET') return { body: [] }
    if (call.url === '/api/sessions/s1/report') return { body: REPORT }
    if (call.url === '/api/sessions/s1/human-scores') {
      const body = call.body as { scores: Array<{ rubric_id: string; score: number }> }
      const first = body.scores[0]!
      return { body: { human_scores: { [first.rubric_id]: first.score } } }
    }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

async function unlock(token: string) {
  await userEvent.type(screen.getByLabelText('Panel token'), token)
  await userEvent.click(screen.getByRole('button', { name: 'Open panel' }))
}

describe('Panel report', () => {
  it('asks for the panel token and rejects a wrong one', async () => {
    panelBackend()
    renderAt('/panel/s1')
    await unlock('wrong')
    expect(await screen.findByRole('alert')).toHaveTextContent('That panel token is not correct.')
    expect(screen.queryByText(PANEL_BANNER)).not.toBeInTheDocument()
  })

  it('shows the banner, the masked answer with accepted quotes marked, and flags', async () => {
    panelBackend()
    renderAt('/panel/s1')
    await unlock(TOKEN)
    expect(await screen.findByText(PANEL_BANNER)).toBeInTheDocument()
    const marks = document.querySelectorAll('mark')
    expect([...marks].map((m) => m.textContent)).toEqual(['keeps all left rows'])
    expect(screen.getByText('<PERSON_1>')).toHaveClass('font-mono')
    expect(screen.getByText('Quote not found')).toBeInTheDocument()
    expect(screen.getByText(/needs human review/i)).toBeInTheDocument()
  })

  it("saves the panel member's own score when the field loses focus", async () => {
    const calls = panelBackend()
    renderAt('/panel/s1')
    await unlock(TOKEN)
    await screen.findByText(PANEL_BANNER)
    const inputs = screen.getAllByLabelText('Your score')
    expect(inputs).toHaveLength(2)
    fireEvent.change(inputs[0]!, { target: { value: '3' } })
    fireEvent.blur(inputs[0]!)
    await waitFor(() => expect(screen.getByText('Saved')).toBeInTheDocument())
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.body).toEqual({ scores: [{ rubric_id: 'data-sql-001-r1', score: 3 }] })
    expect(put?.headers['X-Panel-Token']).toBe(TOKEN)
    const stats = screen.getByText('Panel scores entered').closest('div')!
    expect(within(stats).getByText('1')).toBeInTheDocument()
  })

  it('rejects an out-of-range score without calling the server', async () => {
    const calls = panelBackend()
    renderAt('/panel/s1')
    await unlock(TOKEN)
    await screen.findByText(PANEL_BANNER)
    const input = screen.getAllByLabelText('Your score')[0]!
    fireEvent.change(input, { target: { value: '7' } })
    fireEvent.blur(input)
    expect(await screen.findByText('Use a whole number from 0 to 5.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })
})
