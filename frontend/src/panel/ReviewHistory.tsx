import { useEffect, useId, useState } from 'react'
import { ApiError, getReviewHistory, type ReviewEvent } from '@/api/client'
import { ErrorNotice } from '@/components/ErrorNotice'
import { usePanel } from '@/panel/PanelAuth'

const timestamp = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium',
  timeStyle: 'medium',
  timeZone: 'UTC',
})

function action(event: ReviewEvent) {
  if (event.retry_attempt !== null) return `Requested AI scoring retry (attempt ${event.retry_attempt})`
  if (event.score === null) return event.previous === null ? 'Cleared score' : `Cleared score of ${event.previous}/5`
  if (event.previous === null) return `Scored ${event.score}/5`
  return `Changed score from ${event.previous}/5 to ${event.score}/5`
}

export function ReviewHistory({ sessionId }: { sessionId: string }) {
  return <SessionHistory key={sessionId} sessionId={sessionId} />
}

function SessionHistory({ sessionId }: { sessionId: string }) {
  const { token, handleAuthError } = usePanel()
  const [request, setRequest] = useState(0)
  const [events, setEvents] = useState<ReviewEvent[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const id = useId()
  const open = request > 0
  const loading = open && !events && !error

  function load(next: number) {
    setEvents(null)
    setError(null)
    setRequest(next)
  }

  useEffect(() => {
    if (!request) return
    let cancelled = false
    getReviewHistory(sessionId, token)
      .then(rows => {
        if (!cancelled) setEvents(rows)
      })
      .catch((err: unknown) => {
        if (cancelled || handleAuthError(err, token)) return
        setError(err instanceof ApiError ? err.message : 'Review history could not be loaded.')
      })
    return () => { cancelled = true }
  }, [request, sessionId, token, handleAuthError])

  return (
    <section aria-label="Review history" className="rounded-md border border-hairline bg-surface px-5">
      <div className="flex flex-wrap items-center justify-between gap-2 py-3">
        <button type="button" className="min-h-10 font-medium underline underline-offset-4"
          aria-expanded={open} aria-controls={id} onClick={() => load(open ? 0 : 1)}>
          {open ? 'Hide review history' : 'Show review history'}
        </button>
        {open && (
          <button type="button" disabled={loading} onClick={() => load(request + 1)}
            className="min-h-10 rounded-md border border-input-border px-3 text-sm font-medium disabled:opacity-60">
            {error ? 'Retry history' : 'Refresh history'}
          </button>
        )}
      </div>
      <div id={id} hidden={!open} className="space-y-3 pb-4 text-sm">
        {loading && <p role="status">Loading review history…</p>}
        {error && <ErrorNotice message={error} tone="panel" />}
        {events && (
          <p role="status" className="text-ink-muted">
            {events.length ? 'Up to 50 recent changes, newest first. Refresh to see new activity.' : 'No review activity recorded yet.'}
          </p>
        )}
        {events && events.length > 0 && (
          <ol className="max-h-96 divide-y divide-hairline overflow-y-auto" tabIndex={0} aria-label="Recent changes">
            {events.map(event => (
              <li key={event.id} className="flex flex-wrap items-baseline justify-between gap-2 py-3">
                <div className="min-w-0 space-y-1 break-words">
                  <p><strong className="font-medium">{event.panelist}</strong> · {action(event)}</p>
                  <p className="text-ink-muted">Question {event.position}
                    {event.rubric_id !== null && <span className="ml-3 break-all font-mono">{event.rubric_id}</span>}
                  </p>
                </div>
                <time className="text-ink-muted" dateTime={event.created_at}>
                  {timestamp.format(new Date(event.created_at))} UTC
                </time>
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  )
}
