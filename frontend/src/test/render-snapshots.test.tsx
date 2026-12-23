/// <reference types="node" />
// Renders every screen once (a smoke test). With SNAPSHOT_DIR set, it also writes each
// screen as HTML so `tasks.py ui-check` can run copy-lint on the real UI text.
import { writeFileSync } from 'node:fs'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { it } from 'vitest'
import { DUMMY_CANDIDATE, dummyCv, fakeBackend, jobsRoute, renderAt, renderInterview } from '@/test/helpers'

const OUT = process.env.SNAPSHOT_DIR
const CSS = process.env.SNAPSHOT_CSS ?? ''

function save(name: string) {
  if (!OUT) return
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta property="og:site_name" content="Interview Beacon"><title>Interview Beacon</title><link rel="stylesheet" href="${CSS}"></head><body>${document.body.innerHTML}</body></html>`
  writeFileSync(`${OUT}/${name}.html`, html)
}

const Q = { position: 1, total: 2, qid: 'data-sql-001', question: 'How do NULL values behave in SQL comparisons and aggregates?', topic: 'sql', difficulty: 2 }
const REPORT = {
  session_id: 'ed9db311', role: 'data', status: 'completed', created_at: '2026-12-09T10:00:00Z',
  notice: 'AI-assisted first-round notes. Scores are suggestions grounded in quoted evidence. A question gets a score only if every rubric item passed the grounding check; otherwise it is marked for human review. A human panel makes every hiring decision.',
  summary: { questions_planned: 2, questions_answered: 1, questions_scoring: 0, accepted_items: 1, flagged_items: 1, questions_needing_review: 1, mean_question_score: null, human_scored_items: 1 },
  questions: [{
    position: 1, qid: 'data-sql-008', question: Q.question, topic: 'sql', difficulty: 2, answered: true, scoring: false,
    masked_answer: 'Hi, I am <PERSON_1> from <COLLEGE_1>. Any comparison with NULL gives unknown, so WHERE drops those rows. COUNT(*) counts every row but COUNT(col) skips NULLs.',
    items: [
      { rubric_id: 'data-sql-008-r1', criterion: 'States that comparisons with NULL are unknown', score: 4, evidence_quotes: ['comparison with NULL gives unknown'], rationale: 'Correct three-valued logic.', status: 'accepted', accepted: true },
      { rubric_id: 'data-sql-008-r2', criterion: 'Explains IS NULL / IS NOT NULL', score: 2, evidence_quotes: ['use IS NULL instead'], rationale: '', status: 'quote_not_found', accepted: false },
    ],
    accepted_items: 1, flagged_items: 1, question_score: null, needs_human_review: true,
    review_reason: '1 rubric item(s) flagged by the grounding check', human_scores: [
      { rubric_id: 'data-sql-008-r1', panelist: 'Asha (dummy)', score: 4, mine: true },
      { rubric_id: 'data-sql-008-r1', panelist: 'Ben (dummy)', score: 3, mine: false },
    ],
  }],
}

it('writes HTML snapshots of every screen', async () => {
  fakeBackend((call) => {
    const jobs = jobsRoute(call)
    if (jobs) return jobs
    if (call.url === '/api/panel/login') return { body: { token: 't', expires_at: '2026-12-09T18:00:00Z', panelist: { username: 'panel.asha', display_name: 'Asha (dummy)' } } }
    if (call.url === '/api/sessions/s1') return { body: { session_id: 's1', role: 'data', num_questions: 2, status: 'active' } }
    if (call.url === '/api/sessions/s1/next') return { body: { done: false, question: Q } }
    if (call.url === '/api/sessions' && call.method === 'GET') return { body: [{ session_id: 'ed9db3115f2d', role: 'data', status: 'completed', created_at: '2026-12-09T10:00:00Z', num_questions: 2, questions_answered: 1, questions_scoring: 0, questions_needing_review: 1 }] }
    if (call.url.endsWith('/report')) return { body: REPORT }
    if (call.url === '/api/search/answers') return { body: [{ session_id: 'ed9db3115f2d', candidate_name: 'Dummyfirst Dummylast', job_title: 'Data Engineer', role: 'data', position: 1, question: Q.question, topic: 'sql', snippet: 'I am <PERSON_1>. A window function keeps every row.', question_score: 3.5, scoring: false, needs_human_review: true }] }
    return { status: 404, body: { error: 'x', message: 'x' } }
  })
  // Candidate portal: list -> details -> form -> prepare, in one render (the form lives in memory)
  let view = renderAt('/')
  await screen.findByText('Data Engineer')
  save('positions')
  await userEvent.click(screen.getByLabelText(/Data Engineer/))
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))
  await screen.findByRole('heading', { name: 'Job description' })
  save('position-details')
  await userEvent.click(screen.getByRole('link', { name: 'Apply for this position' }))
  await screen.findByLabelText('First name')
  save('candidate-form')
  const c = DUMMY_CANDIDATE
  await userEvent.type(screen.getByLabelText('First name'), c.first_name)
  await userEvent.type(screen.getByLabelText('Last name'), c.last_name)
  await userEvent.type(screen.getByLabelText('Email'), c.email)
  await userEvent.type(screen.getByLabelText('Contact number'), c.phone)
  await userEvent.selectOptions(screen.getByLabelText('Current experience'), c.experience)
  await userEvent.type(screen.getByLabelText(/Message to the panel/), c.message)
  await userEvent.upload(screen.getByLabelText('Upload your CV'), dummyCv())
  await userEvent.click(screen.getByRole('button', { name: 'Next' }))
  await screen.findByRole('button', { name: 'Start technical round' })
  save('prepare'); view.unmount()
  view = renderInterview('s1')
  await screen.findByRole('heading', { name: Q.question })
  save('interview'); view.unmount()
  view = renderAt('/panel')
  save('panel-gate')
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), 'dummy-password-123')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await screen.findByText('Open report')
  save('panel-sessions'); view.unmount()
  view = renderAt('/panel/s1')
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), 'dummy-password-123')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await screen.findByText(/Human panel decides/)
  save('report'); view.unmount()
  view = renderAt('/panel/search')
  await userEvent.type(screen.getByLabelText('Username'), 'panel.asha')
  await userEvent.type(screen.getByLabelText('Password'), 'dummy-password-123')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await userEvent.type(await screen.findByLabelText("Search candidates' answers"), 'window function')
  await userEvent.click(screen.getByRole('button', { name: 'Search' }))
  await screen.findByText('1 answer found')
  save('panel-search'); view.unmount()
})
