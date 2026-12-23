import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { fakeBackend, renderAt } from '@/test/helpers'

function row(n: number) {
  return {
    session_id: `s${n}`, candidate_name: `Dummy ${n}`, role: 'data', job_title: 'Engineer',
    status: 'completed', created_at: '2026-12-20T09:00:00Z', num_questions: 2,
    questions_answered: 2, questions_scoring: 0, questions_needing_review: n === 51 ? 1 : 0,
  }
}

async function open(total: number, failFirst = false) {
  const calls = fakeBackend(({ url }) => {
    if (url === '/api/panel/login') {
      return { body: { token: 'dummy', panelist: { username: 'reviewer', display_name: 'Reviewer' } } }
    }
    if (failFirst) {
      failFirst = false
      return { status: 503, body: { error: 'busy', message: 'Try later.' } }
    }
    const offset = Number(new URL(url, 'http://localhost').searchParams.get('offset'))
    return { body: Array.from({ length: total }, (_, i) => row(i + 1)).slice(offset, offset + 50) }
  })
  renderAt('/panel')
  await userEvent.type(screen.getByLabelText('Username'), 'reviewer')
  await userEvent.type(screen.getByLabelText('Password'), 'dummy-password-123')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  return calls
}

it('keeps the local review filter across pages and reaches sessions beyond the first 50', async () => {
  const calls = await open(52)
  await screen.findByText('Dummy 1')
  expect(screen.queryByText('Dummy 26')).toBeNull()
  await userEvent.click(screen.getByRole('checkbox'))
  expect(screen.getByText(/No flagged sessions/)).toBeVisible()
  await userEvent.click(screen.getByRole('link', { name: 'Older' }))
  await userEvent.click(await screen.findByRole('link', { name: 'Older' }))
  await screen.findByText('Dummy 51')
  expect(screen.queryByText('Dummy 52')).toBeNull()
  expect(screen.getByRole('link', { name: 'Score first' })).toHaveAttribute('href', '/panel/s51?review=first')
  expect(screen.queryByRole('link', { name: 'Older' })).toBeNull()
  expect(calls.at(-1)?.url).toBe('/api/sessions?offset=50')
  await userEvent.click(screen.getByRole('checkbox'))
  await screen.findByText('Dummy 52')
  await userEvent.click(screen.getByRole('link', { name: 'Newer' }))
  await screen.findByText('Dummy 26')
})

it('removes the older link on an exact final page and refreshes without leaving the page', async () => {
  const calls = await open(25)
  await screen.findByText('Dummy 25')
  expect(screen.queryByRole('link', { name: 'Older' })).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  await screen.findByText('Dummy 25')
  expect(calls.filter(c => c.url === '/api/sessions')).toHaveLength(2)
})

it('retries an initial error and shows the empty state', async () => {
  await open(0, true)
  await screen.findByRole('alert')
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await screen.findByText(/No interviews yet/)
  expect(screen.queryByRole('alert')).toBeNull()
})
