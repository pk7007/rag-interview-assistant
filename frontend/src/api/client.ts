// The only place the front end talks to the backend. Every call goes to /api/..., which Vite
// forwards to FastAPI (see vite.config.ts). Errors always become an ApiError with the backend's
// {error, message} shape, so screens can show one consistent message.

import type {
  AnswerOut,
  CandidateIn,
  CandidatePage,
  CandidateSort,
  DiscoveryResults,
  HumanScoresOut,
  Job,
  JobDetailOut,
  LoginOut,
  NextQuestionOut,
  SessionOut,
  StartOut,
  SessionReport,
  SessionSummary,
  SortDirection,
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
  /** A plain object is sent as JSON; FormData as a multipart upload (the browser sets its type). */
  body?: FormData | Record<string, unknown>
  token?: string // a panel sign-in token, sent as Authorization: Bearer
  /** Give up after this long, so a stalled server never leaves a screen loading for ever. */
  timeoutMs?: number
  idempotencyKey?: string
}

const DEFAULT_TIMEOUT_MS = 30_000
// Starting the round uploads the CV (up to 2 MB); giving up too early invites a second application.
const START_TIMEOUT_MS = 120_000

function deadline(ms: number): AbortSignal {
  if (typeof AbortSignal.timeout === 'function') return AbortSignal.timeout(ms)
  const controller = new AbortController()
  // Keep the deadline active while the caller reads JSON or a CV.
  setTimeout(() => controller.abort(new DOMException('Timed out', 'TimeoutError')), ms)
  return controller.signal
}

function isTimeout(err: unknown): boolean {
  // This client only aborts on deadlines. Older engines ignore abort(reason).
  return err instanceof DOMException && (err.name === 'TimeoutError' || err.name === 'AbortError')
}

function timedOut(): ApiError {
  return new ApiError(0, 'timeout', 'The server took too long to reply. Please try again.')
}

/** Send the request; a non-2xx reply becomes an ApiError. Returns the raw Response. */
async function send(path: string, options: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = {}
  let body: BodyInit | undefined
  if (options.body instanceof FormData) {
    body = options.body // no Content-Type: the browser adds multipart with its boundary
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  if (options.token) headers.Authorization = `Bearer ${options.token}`
  if (options.idempotencyKey) headers['Idempotency-Key'] = options.idempotencyKey

  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? 'GET',
      headers,
      body,
      signal: deadline(options.timeoutMs ?? DEFAULT_TIMEOUT_MS),
    })
  } catch (err) {
    throw isTimeout(err) ? timedOut() : unreachable()
  }
  if (response.ok) return response

  const data: unknown = await response.json().catch(() => NOT_JSON)
  if (isRecord(data) && typeof data.error === 'string') {
    const message = typeof data.message === 'string' ? data.message : `Request failed (HTTP ${response.status}).`
    throw new ApiError(response.status, data.error, message)
  }
  // No {error, message} body: FastAPI did not answer. The Vite proxy replies 500/502/504
  // with an empty body when the backend is not running.
  if (response.status >= 500) throw unreachable()
  throw new ApiError(response.status, 'http_error', `Request failed (HTTP ${response.status}).`)
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(path, options)
  if (response.status === 204) return undefined as T // e.g. logout: no body by design
  // The timeout also covers reading the body, so map it here too.
  const data: unknown = await response.json().catch((err: unknown) => {
    if (isTimeout(err)) throw timedOut()
    return NOT_JSON
  })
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

export function discoverApplications(token: string, reqId: string, query: string, savedOnly: boolean, offset: number) {
  return request<DiscoveryResults>('/search/candidates', {
    method: 'POST',
    token,
    timeoutMs: 120_000,
    body: { req_id: reqId, q: query.trim(), shortlisted_only: savedOnly, offset },
  })
}

export function setShortlisted(token: string, sessionId: string, selected: boolean) {
  return request<{ selected: boolean }>(`/shortlist/${encodeURIComponent(sessionId)}`, {
    method: 'PUT', token, body: { selected },
  })
}

export function getJob(reqId: string): Promise<JobDetailOut> {
  return request(`/jobs/${encodeURIComponent(reqId)}`)
}

/** Apply for a position and start its technical round: the form as JSON plus the CV file. */
export function startSession(reqId: string, candidate: CandidateIn, cv: File, idempotencyKey?: string): Promise<StartOut> {
  const form = new FormData()
  form.append('application', JSON.stringify({ req_id: reqId, candidate }))
  form.append('cv', cv, cv.name)
  return request('/sessions', { method: 'POST', body: form, timeoutMs: START_TIMEOUT_MS, idempotencyKey })
}

// The candidate routes need the token from startSession (sent as a Bearer header).
export function getSession(sessionId: string, token: string): Promise<SessionOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}`, { token })
}

export function getNextQuestion(sessionId: string, token: string): Promise<NextQuestionOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/next`, { token })
}

export function submitAnswer(sessionId: string, token: string, qid: string, answer: string): Promise<AnswerOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/answers`, {
    method: 'POST',
    token,
    body: { qid, answer }, // returns once the masked answer is stored; scoring runs on the server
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

export function listSessions(token: string, offset = 0): Promise<SessionSummary[]> {
  return request(offset ? `/sessions?offset=${offset}` : '/sessions', { token })
}

export interface CandidateQuery {
  reqId: string
  sort: CandidateSort
  direction: SortDirection
  page: number
  needsReview: boolean
}

/** One position's candidates in the chosen order. No free text is sent, so a GET is fine. */
export function listCandidates(token: string, query: CandidateQuery): Promise<CandidatePage> {
  const params = new URLSearchParams({
    req_id: query.reqId,
    sort: query.sort,
    direction: query.direction,
    page: String(query.page),
  })
  if (query.needsReview) params.set('needs_review', 'true')
  return request(`/candidates?${params.toString()}`, { token })
}

export function getReport(sessionId: string, token: string): Promise<SessionReport> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/report`, { token })
}

/**
 * The candidate's CV as a file. Fetched with the token in a header (never in a URL), so the
 * caller saves the returned Blob itself.
 */
export async function downloadCv(sessionId: string, token: string): Promise<Blob> {
  const response = await send(`/sessions/${encodeURIComponent(sessionId)}/cv`, { token })
  try {
    return await response.blob()
  } catch (err) {
    throw isTimeout(err) ? timedOut() : unreachable()
  }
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

export interface ReviewEvent {
  id: number
  panelist: string
  position: number
  rubric_id: string | null
  previous: number | null
  score: number | null
  retry_attempt: number | null
  created_at: string
}

export function getReviewHistory(sessionId: string, token: string): Promise<ReviewEvent[]> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/review-history`, { token })
}

export function retryScore(sessionId: string, position: number, version: number, token: string) {
  return request<{ attempt: number }>(`/sessions/${encodeURIComponent(sessionId)}/turns/${position}/retry`, {
    method: 'POST', body: { version }, token,
  })
}

export function discoveryJobs(token: string) {
  return request<Job[]>('/discovery/jobs', { token })
}
