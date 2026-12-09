import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, listSessions } from '@/api/client'
import type { SessionSummary } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePanelToken } from '@/panel/PanelToken'

const dateFormat = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

/** Panel: every interview session, newest first, with a link to its report. */
export function PanelSessionsPage() {
  const { token, signOut } = usePanelToken()
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false // ignore a reply that arrives after leaving the page
    listSessions(token)
      .then((rows) => {
        if (!cancelled) setSessions(rows)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Sessions could not be loaded.')
      })
    return () => {
      cancelled = true
    }
  }, [token])

  return (
    <PanelLayout
      actions={
        <Button variant="outline" onClick={signOut} className="h-9 rounded-sm border-input-border">
          Lock panel
        </Button>
      }
    >
      <div className="space-y-8">
        <div className="space-y-2">
          <Eyebrow>Panel review</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Interview sessions
          </h1>
        </div>

        {error ? <ErrorNotice message={error} tone="panel" /> : null}
        {sessions === null && error === null ? <Skeleton className="h-40 w-full" /> : null}
        {sessions !== null && sessions.length === 0 ? (
          <p className="text-ink-muted">No interviews yet. Start one from the candidate screen.</p>
        ) : null}

        {sessions !== null && sessions.length > 0 ? (
          <div className="overflow-x-auto rounded-md border border-hairline bg-surface">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-hairline">
                <tr className="font-mono text-xs tracking-[0.08em] text-ink-muted uppercase">
                  <th scope="col" className="px-4 py-3 font-medium">Started</th>
                  <th scope="col" className="px-4 py-3 font-medium">Role</th>
                  <th scope="col" className="px-4 py-3 font-medium">Answered</th>
                  <th scope="col" className="px-4 py-3 font-medium">For review</th>
                  <th scope="col" className="px-4 py-3 font-medium">Session</th>
                  <th scope="col" className="px-4 py-3 font-medium">
                    <span className="sr-only">Report</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.session_id} className="border-b border-hairline last:border-0">
                    <td className="px-4 py-3">{dateFormat.format(new Date(s.created_at))}</td>
                    <td className="px-4 py-3 uppercase">{s.role}</td>
                    <td className="px-4 py-3 font-mono">
                      {s.questions_answered} / {s.num_questions}
                    </td>
                    <td className="px-4 py-3 font-mono">{s.questions_needing_review}</td>
                    <td className="px-4 py-3 font-mono text-xs text-ink-muted">
                      {s.session_id.slice(0, 8)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        to={`/panel/${s.session_id}`}
                        className="font-medium text-ink underline underline-offset-4"
                      >
                        Open report
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </PanelLayout>
  )
}
