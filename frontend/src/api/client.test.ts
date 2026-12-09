import { describe, expect, it, vi } from 'vitest'
import { fakeBackend } from '@/test/helpers'
import { ApiError, getReport, startSession, submitAnswer } from './client'

describe('api client', () => {
  it('calls the proxied /api path with a JSON body', async () => {
    const calls = fakeBackend(() => ({
      status: 201,
      body: { session_id: 's1', role: 'data', num_questions: 3, status: 'active' },
    }))
    await startSession('data', 3)
    expect(calls[0]).toMatchObject({
      url: '/api/sessions',
      method: 'POST',
      body: { role: 'data', num_questions: 3 },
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
    const err = await startSession('ml', 1).catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network_error' })
  })

  it('sends the panel token as a header, only on panel calls', async () => {
    const calls = fakeBackend(() => ({ body: {} }))
    await getReport('s1', 'secret-token')
    await startSession('ml', 1)
    expect(calls[0]?.headers['X-Panel-Token']).toBe('secret-token')
    expect(calls[1]?.headers['X-Panel-Token']).toBeUndefined()
  })

  it('escapes the session id in the URL', async () => {
    const calls = fakeBackend(() => ({ body: {} }))
    await getReport('a/b?c', 't')
    expect(calls[0]?.url).toBe('/api/sessions/a%2Fb%3Fc/report')
  })
})
