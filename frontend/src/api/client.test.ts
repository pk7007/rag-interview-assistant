import { describe, expect, it, vi } from 'vitest'
import { DUMMY_CANDIDATE, fakeBackend } from '@/test/helpers'
import { ApiError, getReport, logout, saveHumanScore, startSession, submitAnswer } from './client'

describe('api client', () => {
  it('calls the proxied /api path with a JSON body', async () => {
    const calls = fakeBackend(() => ({
      status: 201,
      body: { session_id: 's1', role: 'data', num_questions: 3, status: 'active' },
    }))
    await startSession('REQ-1003', DUMMY_CANDIDATE)
    expect(calls[0]).toMatchObject({
      url: '/api/sessions',
      method: 'POST',
      body: { req_id: 'REQ-1003', candidate: DUMMY_CANDIDATE },
    })
  })

  it("turns the backend's {error, message} into an ApiError", async () => {
    fakeBackend(() => ({
      status: 409,
      body: { error: 'answer_mismatch', message: "question 'x' is not the open question" },
    }))
    const err = await submitAnswer('s1', 'x', 'hi').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 409, code: 'answer_mismatch' })
  })

  it('reports an unreachable server as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const err = await startSession('REQ-1004', DUMMY_CANDIDATE).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network_error' })
  })

  it('treats an empty 5xx from the dev proxy (backend down) as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 502 })))
    const err = await startSession('REQ-1004', DUMMY_CANDIDATE).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network_error' })
  })

  it('rejects a 2xx reply that is not JSON instead of returning null', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('<html></html>', { status: 200 })))
    const err = await getReport('s1', 't').catch((e: unknown) => e)
    expect(err).toMatchObject({ code: 'bad_response' })
  })

  it('sends a cleared human score as null with PUT', async () => {
    const calls = fakeBackend(() => ({ body: { human_scores: {} } }))
    await saveHumanScore('s1', 'q-r1', null, 't')
    expect(calls[0]).toMatchObject({
      method: 'PUT',
      body: { scores: [{ rubric_id: 'q-r1', score: null }] },
    })
  })

  it('sends the sign-in token as a Bearer header, only on panel calls', async () => {
    const calls = fakeBackend(() => ({ body: {} }))
    await getReport('s1', 'secret-token')
    await startSession('REQ-1004', DUMMY_CANDIDATE)
    expect(calls[0]?.headers.Authorization).toBe('Bearer secret-token')
    expect(calls[1]?.headers.Authorization).toBeUndefined()
  })

  it('treats a 204 from logout as success', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })))
    await expect(logout('t')).resolves.toBeUndefined()
  })

  it('escapes the session id in the URL', async () => {
    const calls = fakeBackend(() => ({ body: {} }))
    await getReport('a/b?c', 't')
    expect(calls[0]?.url).toBe('/api/sessions/a%2Fb%3Fc/report')
  })
})
