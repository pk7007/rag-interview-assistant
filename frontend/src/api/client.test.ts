import { describe, expect, it, vi } from 'vitest'
import { DUMMY_CANDIDATE, dummyCv, fakeBackend } from '@/test/helpers'
import { ApiError, downloadCv, getReport, logout, saveHumanScore, startSession, submitAnswer } from './client'

describe('api client', () => {
  it('enforces the deadline without native AbortSignal.timeout', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('AbortSignal', {})
      vi.stubGlobal('fetch', (_url: string, { signal }: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
        }))
      const result = getReport('s1', 't').catch((err: unknown) => err)
      await vi.advanceTimersByTimeAsync(30_000)
      expect(await result).toMatchObject({ code: 'timeout' })
    } finally {
      vi.useRealTimers()
      vi.unstubAllGlobals()
    }
  })

  it('starts a session as a multipart upload: the application JSON plus the CV', async () => {
    const calls = fakeBackend(() => ({
      status: 201,
      body: { session_id: 's1', role: 'data', num_questions: 3, status: 'active' },
    }))
    const cv = dummyCv()
    await startSession('REQ-1003', DUMMY_CANDIDATE, cv)
    expect(calls[0]).toMatchObject({
      url: '/api/sessions',
      method: 'POST',
      body: {
        application: { req_id: 'REQ-1003', candidate: DUMMY_CANDIDATE },
        cv: { name: 'dummy-cv.pdf' },
      },
    })
    // The browser must set the multipart Content-Type (with its boundary), not us.
    expect(calls[0]?.headers['Content-Type']).toBeUndefined()
  })

  it('downloads the CV with the token in a header and returns the file', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('%PDF-1.4', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const blob = await downloadCv('s1', 'secret-token')
    expect(await blob.text()).toBe('%PDF-1.4')
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/sessions/s1/cv')
    expect(url).not.toContain('secret-token')
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer secret-token')
  })

  it('turns a refused CV download into an ApiError', async () => {
    fakeBackend(() => ({ status: 404, body: { error: 'cv_not_found', message: 'no CV for this session' } }))
    const err = await downloadCv('s1', 't').catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 404, code: 'cv_not_found' })
  })

  it("turns the backend's {error, message} into an ApiError", async () => {
    fakeBackend(() => ({
      status: 409,
      body: { error: 'answer_mismatch', message: "question 'x' is not the open question" },
    }))
    const err = await submitAnswer('s1', 'cand-token', 'x', 'hi').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 409, code: 'answer_mismatch' })
  })

  it('reports an unreachable server as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const err = await startSession('REQ-1004', DUMMY_CANDIDATE, dummyCv()).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network_error' })
  })

  it('treats an empty 5xx from the dev proxy (backend down) as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 502 })))
    const err = await startSession('REQ-1004', DUMMY_CANDIDATE, dummyCv()).catch((e: unknown) => e)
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
    await startSession('REQ-1004', DUMMY_CANDIDATE, dummyCv())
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

  it('gives up on a stalled request with a clear timeout error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('timed out', 'TimeoutError')))
    const err = await getReport('s1', 't').catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'timeout' })
  })

  it('gives starting the round 2 minutes (CV upload) and every other call 30 s (scoring runs on the server)', async () => {
    const timeout = vi.spyOn(AbortSignal, 'timeout')
    fakeBackend(() => ({ body: { received: true, position: 1, session_complete: false } }))
    await submitAnswer('s1', 'cand-token', 'q', 'an answer')
    await getReport('s1', 't')
    await startSession('REQ-1004', DUMMY_CANDIDATE, dummyCv())
    expect(timeout.mock.calls.map((c) => c[0])).toEqual([30_000, 30_000, 120_000])
  })

  it('maps a timeout while reading the reply to the same clear error', async () => {
    const reply = new Response('{}', { status: 200 })
    vi.spyOn(reply, 'json').mockRejectedValue(new DOMException('timed out', 'TimeoutError'))
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply))
    const err = await getReport('s1', 't').catch((e: unknown) => e)
    expect(err).toMatchObject({ code: 'timeout' })
  })
})
