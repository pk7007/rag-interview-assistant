import { useState } from 'react'
import { ApiError, retryScore } from '@/api/client'
import { usePanel } from '@/panel/PanelAuth'

export function RetryScore({ sessionId, position, version, onRefresh }: {
  sessionId: string
  position: number
  version: number
  onRefresh: () => void
}) {
  const { token, handleAuthError } = usePanel()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function retry() {
    setPending(true)
    setError('')
    try {
      await retryScore(sessionId, position, version, token)
      onRefresh() // a new retry_version remounts this; if not, the finally below frees the button
    } catch (err) {
      if (handleAuthError(err, token)) return
      setError(err instanceof ApiError ? err.message : 'Could not confirm the retry. Refresh the report.')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="space-y-2 text-sm">
      <p>Retry with the saved answer and original rubric, or enter a manual score below.
        A saved panel score prevents a retry.</p>
      <button type="button" className="rounded-md border border-ink px-4 py-2 font-medium"
        disabled={pending} onClick={() => void retry()}>
        {pending ? 'Requesting retry…' : 'Retry AI scoring'}
      </button>
      {error && <p role="alert">{error}{' '}
        <button type="button" className="underline" onClick={onRefresh}>Refresh report</button>
      </p>}
    </div>
  )
}
