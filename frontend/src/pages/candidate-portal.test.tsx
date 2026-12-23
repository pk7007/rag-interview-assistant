import { act, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { routes } from '@/routes'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { DUMMY_CANDIDATE, dummyCv, fakeBackend, jobsRoute, renderAt, type Call } from '@/test/helpers'

const SESSION = { session_id: 's9', role: 'data', num_questions: 5, status: 'active' }
const Q1 = { position: 1, total: 5, qid: 'data-sql-001', question: 'What is a LEFT JOIN?', topic: 'sql', difficulty: 2 }

function portalBackend() {
  return fakeBackend((call: Call) => {
    const jobs = jobsRoute(call)
    if (jobs) return jobs
    if (call.url === '/api/sessions' && call.method === 'POST') {
      return { status: 201, body: { ...SESSION, candidate_token: 'tok-s9' } }
    }
    // The interview routes answer only with the token the application returned.
    if (call.url.startsWith('/api/sessions/s9') && call.headers.Authorization !== 'Bearer tok-s9') {
      return { status: 404, body: { error: 'session_not_found', message: 'nope' } }
    }
    if (call.url === '/api/sessions/s9') return { body: SESSION }
    if (call.url === '/api/sessions/s9/next') return { body: { done: false, question: Q1 } }
    return { status: 404, body: { error: 'not_found', message: 'nope' } }
  })
}

async function fillForm() {
  const c = DUMMY_CANDIDATE
  await userEvent.type(screen.getByLabelText('First name'), c.first_name)
  await userEvent.type(screen.getByLabelText('Last name'), c.last_name)
  await userEvent.type(screen.getByLabelText('Email'), c.email)
  await userEvent.type(screen.getByLabelText('Contact number'), c.phone)
  await userEvent.selectOptions(screen.getByLabelText('Current experience'), c.experience)
  await userEvent.type(screen.getByLabelText(/Message to the panel/), c.message)
  await userEvent.upload(screen.getByLabelText('Upload your CV'), dummyCv())
}

describe('candidate portal', () => {
  it('reuses the application key after the first response is lost', async () => {
    const keys: string[] = []
    fakeBackend(call => {
      const jobs = jobsRoute(call)
      if (jobs) return jobs
      if (call.url === '/api/sessions') {
        keys.push(call.headers['Idempotency-Key']!)
        return { status: 503, body: { error: 'unavailable', message: 'Try the upload again' } }
      }
      return { status: 404, body: {} }
    })
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    for (let i = 0; i < 2; i++) {
      await userEvent.click(await screen.findByRole('button', { name: 'Start technical round' }))
      await screen.findByText('Try the upload again')
    }
    expect(keys).toHaveLength(2)
    expect(keys[0]).toMatch(/^[a-f0-9-]{36}$/)
    expect(keys[1]).toBe(keys[0])
  })
  it('goes from the list to the details, the form, the prep topics and the interview', async () => {
    const calls = portalBackend()
    renderAt('/')

    // Step 1: list and search
    expect(await screen.findByText('Data Engineer')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Search positions'), 'chennai')
    expect(screen.queryByText('Data Engineer')).not.toBeInTheDocument()
    expect(screen.getByText('1 of 2 positions')).toBeInTheDocument()
    await userEvent.clear(screen.getByLabelText('Search positions'))
    await userEvent.click(screen.getByLabelText(/Data Engineer/))
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))

    // Step 2: job description. The tab is named and focus moves to the new page's <main>.
    expect(await screen.findByRole('heading', { name: 'Data Engineer' })).toBeInTheDocument()
    expect(document.title).toBe('Position details · Interview Beacon')
    expect(document.activeElement).toBe(screen.getByRole('main'))
    expect(screen.getByText('Write and tune SQL')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Application steps' })).toHaveTextContent('Position details')
    await userEvent.click(screen.getByRole('link', { name: 'Apply for this position' }))

    // Step 3: the form
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))

    // Step 4: prep topics from the bank, then start
    expect(await screen.findByRole('heading', { name: 'Topics to revise' })).toBeInTheDocument()
    expect(screen.getByText('Modeling')).toBeInTheDocument()
    expect(screen.getByText(/answer 5 questions for Data Engineer/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Start technical round' }))

    expect(await screen.findByRole('heading', { name: Q1.question })).toBeInTheDocument()
    const post = calls.find((c) => c.url === '/api/sessions' && c.method === 'POST')
    expect(post?.body).toMatchObject({
      application: { req_id: 'REQ-1003', candidate: DUMMY_CANDIDATE },
      cv: { name: 'dummy-cv.pdf' },
    })
  })

  it('requires a CV and refuses a wrong type or a file over 2 MB before sending anything', async () => {
    const calls = portalBackend()
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    const c = DUMMY_CANDIDATE
    await userEvent.type(screen.getByLabelText('First name'), c.first_name)
    await userEvent.type(screen.getByLabelText('Last name'), c.last_name)
    await userEvent.type(screen.getByLabelText('Email'), c.email)
    await userEvent.type(screen.getByLabelText('Contact number'), c.phone)
    await userEvent.selectOptions(screen.getByLabelText('Current experience'), c.experience)
    await userEvent.type(screen.getByLabelText(/Message to the panel/), c.message)
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))

    const cvInput = screen.getByLabelText('Upload your CV')
    expect(cvInput).toHaveFocus()
    expect(cvInput).toHaveAccessibleDescription(/Upload your CV as a PDF or Word/)

    // userEvent.upload honours `accept`; turn that off to simulate "All files" in the picker.
    const user = userEvent.setup({ applyAccept: false })
    await user.upload(cvInput, new File(['hello'], 'notes.txt', { type: 'text/plain' }))
    expect(cvInput).toHaveAccessibleDescription(/Choose a PDF or Word \(.docx\) file/)
    await user.upload(cvInput, dummyCv('big.pdf', 2 * 1024 * 1024 + 1))
    expect(cvInput).toHaveAccessibleDescription(/2 MB or less/)
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.queryByRole('heading', { name: 'Topics to revise' })).not.toBeInTheDocument()

    await user.upload(cvInput, dummyCv())
    expect(screen.getByText('dummy-cv.pdf')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByRole('heading', { name: 'Topics to revise' })).toBeInTheDocument()
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
  })

  it('says where to fix a CV the server refused', async () => {
    fakeBackend((call: Call) => {
      const jobs = jobsRoute(call)
      if (jobs) return jobs
      return { status: 415, body: { error: 'cv_type', message: 'the CV must be a PDF or a Word (.docx) file' } }
    })
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Start technical round' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/choose another file/)
  })

  it('shows field errors in place and sends nothing until the form is valid', async () => {
    const calls = portalBackend()
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await userEvent.type(screen.getByLabelText('Email'), 'not-an-email')
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))

    const first = screen.getByLabelText('First name')
    expect(first).toHaveFocus()
    expect(first).toHaveAttribute('aria-invalid', 'true')
    expect(first).toHaveAccessibleDescription('Enter your first name.')
    expect(screen.getByLabelText('Email')).toHaveAccessibleDescription('Enter an email like name@example.com.')
    expect(screen.queryByRole('heading', { name: 'Topics to revise' })).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('sends a reload of the prepare step back to the form (the form is kept in memory only)', async () => {
    portalBackend()
    renderAt('/prepare/REQ-1003')
    expect(await screen.findByLabelText('First name')).toBeInTheDocument()
  })

  it('explains a position that is no longer open', async () => {
    portalBackend()
    renderAt('/positions/REQ-9999')
    const alert = await screen.findByRole('alert')
    expect(within(alert).getByText(/not open any more/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })

  it('retries a failed preparation load without losing the application or starting a session', async () => {
    let loads = 0
    const calls = fakeBackend((call) => {
      if (call.url === '/api/jobs/REQ-1003' && ++loads === 2) {
        return { status: 503, body: { error: 'unavailable', message: 'Temporary failure' } }
      }
      return jobsRoute(call) ?? { status: 404, body: null }
    })
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    const retry = await screen.findByRole('button', { name: 'Try again' })
    const start = screen.getByRole('button', { name: 'Start technical round' })
    expect(start).toBeDisabled()
    await userEvent.click(retry)
    await screen.findByRole('heading', { name: 'Topics to revise' })
    expect(start).toBeEnabled()
    await userEvent.click(screen.getByRole('link', { name: 'Previous' }))
    expect(await screen.findByLabelText('First name')).toHaveValue('Dummyfirst')
    expect(screen.getByText('dummy-cv.pdf')).toBeInTheDocument()
    expect(calls.some(call => call.method === 'POST')).toBe(false)
  })

  it('does not open a position that the search has hidden', async () => {
    portalBackend()
    renderAt('/')
    await userEvent.click(await screen.findByLabelText(/Data Engineer/))
    expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled()
    await userEvent.type(screen.getByLabelText('Search positions'), 'chennai')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  })

  it('keeps the form when going back from Prepare (in memory, same position)', async () => {
    portalBackend()
    renderAt('/apply/REQ-1003')
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByRole('heading', { name: 'Topics to revise' })
    await userEvent.click(screen.getByRole('link', { name: 'Previous' }))
    expect(await screen.findByLabelText('First name')).toHaveValue('Dummyfirst') // same position: kept
    expect(screen.getByText('dummy-cv.pdf')).toBeInTheDocument() // the chosen CV is kept too
  })

  it('shows nothing evaluative on the candidate screens', async () => {
    portalBackend()
    renderAt('/')
    await screen.findByText('Data Engineer')
    expect(document.body.textContent).not.toMatch(/score|rubric/i)
  })

  it('does not lead back to the prepare step (and a second application) after starting', async () => {
    portalBackend()
    const router = createMemoryRouter(routes, { initialEntries: ['/positions/REQ-1003', '/apply/REQ-1003'], initialIndex: 1 })
    render(<RouterProvider router={router} />)
    await screen.findByRole('heading', { name: 'Apply for Data Engineer' })
    await fillForm()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Start technical round' }))
    await screen.findByRole('heading', { name: Q1.question })
    await act(() => router.navigate(-1))
    // Back lands on the form's place, which now offers to continue instead of a new application.
    expect(await screen.findByRole('link', { name: 'Continue your interview' })).toHaveAttribute('href', '/interview/s9')
    expect(screen.queryByLabelText('First name')).not.toBeInTheDocument()
  })
})
