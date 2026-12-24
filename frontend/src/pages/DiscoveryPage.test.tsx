import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { DUMMY_JOBS, fakeBackend, renderAt } from '@/test/helpers'

function setup(fail = false) {
  const calls = fakeBackend(call => {
    if (call.url === '/api/panel/login') return { body: {
      token: 'token', expires_at: '2027-12-09T18:00:00Z',
      panelist: { username: 'test', display_name: 'Panelist' },
    } }
    if (call.url === '/api/discovery/jobs') return { body: DUMMY_JOBS }
    if (call.url === '/api/search/candidates') {
      const { offset, shortlisted_only } = call.body as { offset: number; shortlisted_only: boolean }
      const results = Array.from({ length: offset ? 1 : 10 }, (_, i) => ({
        session_id: 's' + (offset + i),
        candidate_name: 'Applicant ' + (offset + i),
        experience: '1-3 years',
        shortlisted: shortlisted_only,
        cv_status: i === 1 ? 'disabled' : i === 2 ? 'timeout' : i ? 'unreadable' : 'ready',
        cv_limited: i === 0,
        skills: i ? [] : ['SQL'],
        evidence: i ? [] : [{ requirement: 'Data modeling', source: 'CV', quote: 'I designed SQL schemas.' }],
      }))
      return { body: { total: 11, requirements: ['Data modeling'], results } }
    }
    if (!fail && call.url === '/api/shortlist/s0') return { body: { selected: true } }
    return { status: 503, body: { error: 'unavailable', message: 'Please retry later.' } }
  })
  renderAt('/panel/discover')
  return calls
}

async function choosePosition() {
  await userEvent.type(screen.getByLabelText('Username'), 'test')
  await userEvent.type(screen.getByLabelText('Password'), 'example-password')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  await userEvent.selectOptions(await screen.findByLabelText('Position'), 'REQ-1003')
}

describe('Compare applications', () => {
  it('keeps every application listed (no evidence-only filter) and persists a manual shortlist addition', async () => {
    const calls = setup()
    await choosePosition()
    await userEvent.click(screen.getByText('Review job requirements'))
    expect(await screen.findAllByRole('article')).toHaveLength(10)
    expect(screen.getByText(/CV search timed out/)).toBeInTheDocument()
    expect(screen.getByText(/CV search disabled/)).toBeInTheDocument()
    expect(screen.getByText(/CV search reached/)).toBeInTheDocument()
    expect(calls.find(c => c.url === '/api/discovery/jobs')?.headers.Authorization).toBe('Bearer token')
    expect(calls.find(c => c.url === '/api/search/candidates')).toMatchObject({
      method: 'POST', body: { req_id: 'REQ-1003', q: '', shortlisted_only: false, offset: 0 },
    })
    // P06: applications the search found nothing for stay visible, with a prompt to check them.
    expect(screen.queryByLabelText('Only with evidence on this page')).not.toBeInTheDocument()
    expect(screen.getAllByText('No matching excerpts. Review the original application.')).toHaveLength(9)
    expect(screen.getByText('I designed SQL schemas.')).toBeInTheDocument()
    await userEvent.click(screen.getAllByText('Add to shortlist')[0]!)
    expect(await screen.findByText('Remove from shortlist')).toBeInTheDocument()
    expect(calls.at(-1)).toMatchObject({
      url: '/api/shortlist/s0', method: 'PUT', headers: { Authorization: 'Bearer token' }, body: { selected: true },
    })
  })

  it('compares across pages, limits selection and clears prior excerpts when the query changes', async () => {
    const calls = setup()
    await choosePosition()
    await userEvent.click(screen.getByText('Review job requirements'))
    for (const i of [0, 1, 2]) await userEvent.click(await screen.findByLabelText('Compare Applicant ' + i))
    expect(screen.getByLabelText('Compare Applicant 3')).toBeDisabled()
    await userEvent.click(screen.getByLabelText('Compare Applicant 2'))
    await userEvent.click(screen.getByText('Next page'))
    await userEvent.click(await screen.findByLabelText('Compare Applicant 10'))
    await userEvent.click(screen.getByText('Compare (3/3)'))
    expect(screen.getAllByRole('article')).toHaveLength(3)
    expect(calls.at(-1)?.body).toMatchObject({ offset: 10 })
    await userEvent.type(screen.getByLabelText('Skill or topic (optional)'), 'SQL')
    expect(screen.queryByRole('article')).not.toBeInTheDocument()
  })

  it('preserves the previous shortlist state on write failure', async () => {
    const calls = setup(true)
    await choosePosition()
    await userEvent.type(screen.getByLabelText('Skill or topic (optional)'), 'SQL')
    await userEvent.click(screen.getByLabelText('My shortlist only'))
    await userEvent.click(screen.getByText('Find evidence'))
    const buttons = await screen.findAllByText('Remove from shortlist')
    expect(calls.at(-1)?.body).toMatchObject({ shortlisted_only: true, q: 'SQL' })
    await userEvent.click(buttons[0]!)
    expect(await screen.findByText('Please retry later.')).toBeInTheDocument()
    expect(screen.queryByText('Add to shortlist')).not.toBeInTheDocument()
  })
})
