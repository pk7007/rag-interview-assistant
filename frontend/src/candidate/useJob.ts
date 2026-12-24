import { useEffect, useState } from 'react'
import { ApiError, getJob } from '@/api/client'
import type { JobDetailOut } from '@/api/types'

export interface JobState {
  detail: JobDetailOut | null
  error: string | null
  retry?: () => void
}

/** Load one position's details. A reply that arrives after leaving the page is ignored. */
export function useJob(reqId: string): JobState {
  const [state, setState] = useState<JobState & { reqId: string }>({ reqId, detail: null, error: null })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    getJob(reqId)
      .then((detail) => {
        if (!cancelled) setState({ reqId, detail, error: null })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof ApiError && err.code === 'job_not_found') {
          setState({ reqId, detail: null, error: 'This position is not open any more. Choose another one from the list.' })
          return
        }
        const message = err instanceof ApiError ? err.message : 'The position could not be loaded.'
        const retry = () => {
          setState({ reqId, detail: null, error: null })
          setAttempt(n => n + 1)
        }
        setState({ reqId, detail: null, error: message, retry })
      })
    return () => {
      cancelled = true
    }
  }, [reqId, attempt])

  return state.reqId === reqId ? state : { detail: null, error: null }
}
