import { useEffect, useState } from 'react'
import { ApiError, getJob } from '@/api/client'
import type { JobDetailOut } from '@/api/types'

export interface JobState {
  detail: JobDetailOut | null
  error: string | null
}

/** Load one position's details. A reply that arrives after leaving the page is ignored. */
export function useJob(reqId: string): JobState {
  const [state, setState] = useState<JobState>({ detail: null, error: null })

  useEffect(() => {
    let cancelled = false
    getJob(reqId)
      .then((detail) => {
        if (!cancelled) setState({ detail, error: null })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        const message =
          err instanceof ApiError && err.code === 'job_not_found'
            ? 'This position is not open any more. Choose another one from the list.'
            : err instanceof ApiError
              ? err.message
              : 'The position could not be loaded.'
        setState({ detail: null, error: message })
      })
    return () => {
      cancelled = true
    }
  }, [reqId])

  return state
}
