// The only place the front end talks to the backend. Every call goes to /api/..., which Vite
// forwards to FastAPI (see vite.config.ts). Errors always become an ApiError with the backend's
// {error, message} shape, so screens can show one consistent message.

import type {
  AnswerOut,
  CandidateIn,
  HumanScoresOut,
  Job,
  JobDetailOut,
  LoginOut,
  NextQuestionOut,
  SessionOut,
  SessionReport,
  SessionSummary,
} from './types'

export class ApiError extends Error {
  readonly status: number // HTTP status; 0 when the server could not be reached
  readonly code: string // backend error code, e.g. "answer_mismatch"

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT'
  body?: unknown
  token?: string // a panel sign-in token, sent as Authorization: Bearer
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.token) headers.Authorization = `Bearer ${options.token}`

  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    throw unreachable()
  }

  const data: unknown = await response.json().catch(() => NOT_JSON)
  if (!response.ok) {
    if (isRecord(data) && typeof data.error === 'string') {
      const message = typeof data.message === 'string' ? data.message : `Request failed (HTTP ${response.status}).`
      throw new ApiError(response.status, data.error, message)
    }
    // No {error, message} body: FastAPI did not answer. The Vite proxy replies 500/502/504
    // with an empty body when the backend is not running.
    if (response.status >= 500) throw unreachable()
    throw new ApiError(response.status, 'http_error', `Request failed (HTTP ${response.status}).`)
  }
  if (response.status === 204) return undefined as T // e.g. logout: no body by design
  if (data === NOT_JSON) {
    throw new ApiError(response.status, 'bad_response', 'The server sent an unexpected reply.')
  }
  // The shape is trusted here: types.ts mirrors the backend's Pydantic response models.
  return data as T
}

const NOT_JSON = Symbol('not-json')

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function unreachable(): ApiError {
  return new ApiError(0, 'network_error', 'The interview server cannot be reached. Is it running?')
}

// ---- candidate --------------------------------------------------------------------------------

export function listJobs(): Promise<Job[]> {
  return request('/jobs')
}

export function getJob(reqId: string): Promise<JobDetailOut> {
  return request(`/jobs/${encodeURIComponent(reqId)}`)
}

/** Apply for a position and start its technical round. */
export function startSession(reqId: string, candidate: CandidateIn): Promise<SessionOut> {
  return request('/sessions', { method: 'POST', body: { req_id: reqId, candidate } })
}

export function getSession(sessionId: string): Promise<SessionOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}`)
}

export function getNextQuestion(sessionId: string): Promise<NextQuestionOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/next`)
}

export function submitAnswer(sessionId: string, qid: string, answer: string): Promise<AnswerOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/answers`, {
    method: 'POST',
    body: { qid, answer },
  })
}

// ---- panel sign-in ---------------------------------------------------------------------------

export function login(username: string, password: string): Promise<LoginOut> {
  return request('/panel/login', { method: 'POST', body: { username, password } })
}

export function logout(token: string): Promise<void> {
  return request('/panel/logout', { method: 'POST', token })
}

// ---- panel (needs a sign-in token) ------------------------------------------------------------

export function listSessions(token: string): Promise<SessionSummary[]> {
  return request('/sessions', { token })
}

export function getReport(sessionId: string, token: string): Promise<SessionReport> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/report`, { token })
}

export function saveHumanScore(
  sessionId: string,
  rubricId: string,
  score: number | null,
  token: string,
): Promise<HumanScoresOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/human-scores`, {
    method: 'PUT',
    body: { scores: [{ rubric_id: rubricId, score }] },
    token,
  })
}
