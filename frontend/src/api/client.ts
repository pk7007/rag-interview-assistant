// The only place the front end talks to the backend. Every call goes to /api/..., which Vite
// forwards to FastAPI (see vite.config.ts). Errors always become an ApiError with the backend's
// {error, message} shape, so screens can show one consistent message.

import type {
  AnswerOut,
  HumanScoresOut,
  NextQuestionOut,
  Role,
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
  panelToken?: string
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (options.panelToken) headers['X-Panel-Token'] = options.panelToken

  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    throw new ApiError(0, 'network_error', 'The interview server cannot be reached. Is it running?')
  }

  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const err = (data ?? {}) as { error?: unknown; message?: unknown }
    throw new ApiError(
      response.status,
      typeof err.error === 'string' ? err.error : 'http_error',
      typeof err.message === 'string' ? err.message : `Request failed (HTTP ${response.status}).`,
    )
  }
  return data as T
}

// ---- candidate --------------------------------------------------------------------------------

export function startSession(role: Role, numQuestions: number): Promise<SessionOut> {
  return request('/sessions', { method: 'POST', body: { role, num_questions: numQuestions } })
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

// ---- panel (needs the panel token) ------------------------------------------------------------

export function listSessions(panelToken: string): Promise<SessionSummary[]> {
  return request('/sessions', { panelToken })
}

export function getReport(sessionId: string, panelToken: string): Promise<SessionReport> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/report`, { panelToken })
}

export function saveHumanScore(
  sessionId: string,
  rubricId: string,
  score: number | null,
  panelToken: string,
): Promise<HumanScoresOut> {
  return request(`/sessions/${encodeURIComponent(sessionId)}/human-scores`, {
    method: 'PUT',
    body: { scores: [{ rubric_id: rubricId, score }] },
    panelToken,
  })
}
