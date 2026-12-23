import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { expect, it } from 'vitest'
import type { ReviewEvent } from '@/api/client'
import { PanelGate } from '@/panel/PanelAuth'
import { fakeBackend } from '@/test/helpers'
import { ReviewHistory } from './ReviewHistory'

const item: ReviewEvent = {
  id: 1, panelist: 'Dummy Reviewer', position: 1, rubric_id: 'sql-r1',
  previous: null, score: 0, retry_attempt: null, created_at: '2026-01-01T12:00:00Z',
}

const view = (id: string) => (
  <MemoryRouter><PanelGate><ReviewHistory sessionId={id} /></PanelGate></MemoryRouter>
)
const click = (name: string) => userEvent.click(screen.getByRole('button', { name }))

async function setup(history: () => Promise<{ status?: number; body: unknown }>) {
  const calls = fakeBackend(async call => {
    if (call.url === '/api/panel/login') {
      return { body: { token: 'dummy', panelist: { display_name: 'Tester', username: 'tester' } } }
    }
    return history()
  })
  const { rerender } = render(view('one/two'))
  await userEvent.type(screen.getByLabelText('Username'), 'tester')
  await userEvent.type(screen.getByLabelText('Password'), 'dummy-pass')
  await click('Sign in')
  await screen.findByText('Show review history')
  return { calls, rerender }
}

it('fetches only on demand and distinguishes zeros, changes, clears and retries', async () => {
  const events = [
    { ...item, id: 4, retry_attempt: 1, score: null, rubric_id: null },
    { ...item, id: 3, previous: 0, score: null },
    { ...item, id: 2, previous: 5 },
    item,
  ]
  const { calls } = await setup(async () => ({ body: events }))
  expect(calls).toHaveLength(1)
  await click('Show review history')
  await screen.findByText(/Scored 0\/5/)
  expect(screen.getByText(/Changed score from 5\/5 to 0\/5/)).toBeVisible()
  expect(screen.getByText(/Cleared score of 0\/5/)).toBeVisible()
  expect(screen.getByText(/Requested AI scoring retry/)).toBeVisible()
  expect(screen.getAllByText('sql-r1')).toHaveLength(3)
  expect(screen.getAllByText(/UTC/)).toHaveLength(4)
  expect(calls[1]).toMatchObject({
    url: '/api/sessions/one%2Ftwo/review-history', method: 'GET', headers: { Authorization: 'Bearer dummy' },
  })
  await click('Hide review history')
  expect(screen.queryByText(/Scored 0\/5/)).toBeNull()
})

it('allows retry, refresh and recovery from an empty response', async () => {
  let attempt = 0
  await setup(async () => {
    attempt += 1
    if (attempt === 1) return { status: 503, body: { error: 'busy', message: 'History unavailable.' } }
    return { body: attempt === 2 ? [] : [item] }
  })
  await click('Show review history')
  await screen.findByRole('alert')
  await click('Retry history')
  await screen.findByText(/No review activity/)
  await click('Refresh history')
  await screen.findByText(/Scored 0\/5/)
})

it('does not display stale history after switching sessions during a fetch', async () => {
  let release!: () => void
  const held = new Promise<void>(resolve => { release = resolve })
  const { rerender } = await setup(async () => {
    await held
    return { body: [item] }
  })
  await click('Show review history')
  expect(screen.getByText(/Loading review history/)).toBeVisible()
  expect(screen.getByText('Refresh history')).toBeDisabled()
  rerender(view('other'))
  release()
  await screen.findByText('Show review history')
  expect(screen.queryByText(/Scored 0\/5/)).toBeNull()
})

it('respects expired sign-in', async () => {
  await setup(async () => ({ status: 401, body: { error: 'panel_auth_required', message: 'Expired' } }))
  await click('Show review history')
  await screen.findByText(/Your session has ended/)
})
