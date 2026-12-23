import { render } from '@testing-library/react'
import { createMemoryRouter, Outlet, RouterProvider } from 'react-router'
import { vi } from 'vitest'
import type { CandidateIn, Job, JobDetailOut } from '@/api/types'
import { ApplicationProvider } from '@/candidate/application'
import { InterviewPage } from '@/pages/InterviewPage'
import { routes } from '@/routes'

/** Two made-up positions for tests. */
export const DUMMY_JOBS: Job[] = [
  {
    req_id: 'REQ-1003', title: 'Data Engineer', role: 'data', experience: '2 - 5 years', location: 'Mumbai',
    posted_at: '2026-12-05', apply_before: '2027-01-12', num_questions: 5,
    description: ['Build batch and streaming pipelines', 'Write and tune SQL'],
  },
  {
    req_id: 'REQ-1005', title: 'Machine Learning Engineer', role: 'ml', experience: '3 - 6 years',
    location: 'Chennai', posted_at: '2026-11-27', apply_before: '2027-01-05', num_questions: 4,
    description: ['Train and deploy models'],
  },
]

export function dummyJobDetail(reqId: string): JobDetailOut | undefined {
  const job = DUMMY_JOBS.find((j) => j.req_id === reqId)
  if (!job) return undefined
  return { job, prep_topics: [{ topic: 'SQL', concepts: ['Modeling', 'Performance', 'Warehouse'] }] }
}

/** Answers /api/jobs and /api/jobs/:id from the dummy jobs; null for any other URL. */
export function jobsRoute(call: Call): { status?: number; body: unknown } | null {
  if (call.url === '/api/jobs') return { body: DUMMY_JOBS }
  const match = /^\/api\/jobs\/(.+)$/.exec(call.url)
  if (!match) return null
  const detail = dummyJobDetail(decodeURIComponent(match[1] ?? ''))
  return detail ? { body: detail } : { status: 404, body: { error: 'job_not_found', message: 'no open position' } }
}

/** Made-up application form details for tests (never real candidate data). */
export const DUMMY_CANDIDATE: CandidateIn = {
  first_name: 'Dummyfirst',
  last_name: 'Dummylast',
  email: 'dummy@example.com',
  phone: '+91 90000 00000',
  experience: '1-3 years',
  message: 'Applying for the dummy role.',
}

export interface Call {
  url: string
  method: string
  headers: Record<string, string>
  body: unknown
}

/** A made-up CV file for tests: the bytes only look like a PDF. */
export function dummyCv(name = 'dummy-cv.pdf', size?: number): File {
  const content = size === undefined ? '%PDF-1.4 dummy' : 'x'.repeat(size)
  return new File([content], name, { type: 'application/pdf' })
}

/** JSON bodies are parsed; a multipart body becomes {application: parsed JSON, cv: File}. */
function readBody(body: RequestInit['body']): unknown {
  if (typeof body === 'string') return JSON.parse(body)
  if (body instanceof FormData) {
    const application = body.get('application')
    return {
      application: typeof application === 'string' ? JSON.parse(application) : application,
      cv: body.get('cv'),
    }
  }
  return undefined
}

/** `body` is sent as JSON; `raw` is sent as it is (for file downloads). */
type Reply = { status?: number; body: unknown; raw?: undefined } | { status?: number; raw: BodyInit; body?: undefined }
type Handler = (call: Call) => Reply | Promise<Reply>

/** Replace window.fetch with a fake backend. Every call is recorded for assertions. */
export function fakeBackend(handler: Handler): Call[] {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const call: Call = {
        url: input,
        method: init.method ?? 'GET',
        headers: (init.headers ?? {}) as Record<string, string>,
        body: readBody(init.body),
      }
      calls.push(call)
      const reply = await handler(call)
      const status = reply.status ?? 200
      if (reply.raw !== undefined) return new Response(reply.raw, { status })
      return new Response(JSON.stringify(reply.body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })
    }),
  )
  return calls
}

/** Render the real route table at `path`. */
export function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return render(<RouterProvider router={router} />)
}

/** Open the interview screen as if this tab had just applied (its token is in memory). */
export function renderInterview(sessionId: string, token = 'cand-token') {
  const router = createMemoryRouter(
    [
      {
        element: (
          <ApplicationProvider initialTokens={{ [sessionId]: token }}>
            <Outlet />
          </ApplicationProvider>
        ),
        children: [{ path: '/interview/:sessionId', element: <InterviewPage /> }],
      },
    ],
    { initialEntries: [`/interview/${sessionId}`] },
  )
  return render(<RouterProvider router={router} />)
}
