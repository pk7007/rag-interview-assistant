import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ApiError, listSessions } from '@/api/client'
import type { SessionSummary } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Skeleton } from '@/components/ui/skeleton'
import { PanelUserBar, usePanel } from '@/panel/PanelAuth'

const dateFormat = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
// The API returns up to 50 rows. Keep a lookahead so an exact last page has no empty next link.
const PAGE_SIZE = 25
const navStyle = 'inline-flex min-h-10 items-center rounded-md border border-input-border bg-surface px-3 text-sm font-medium text-ink hover:underline'

/** Panel: every interview session, newest first, with a link to its report. */
export function PanelSessionsPage() {
  const [params] = useSearchParams()
  const page = Number(params.get('page'))
  const current = Number.isInteger(page) && page > 0 && Number.isSafeInteger(page * PAGE_SIZE) ? page : 1
  return <Sessions key={current} page={current} />
}

function Sessions({ page }: { page: number }) {
  const { token, handleAuthError } = usePanel()
  const [sessions, setSessions] = useState<SessionSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [params, setParams] = useSearchParams()
  const reviewOnly = params.get('filter') === 'review'
  const offset = (page - 1) * PAGE_SIZE
  const rows = sessions?.slice(0, PAGE_SIZE) ?? []
  const flagged = rows.filter(s => s.questions_needing_review > 0)
  const visible = reviewOnly ? flagged : rows
  function pageLink(next: number) {
    const query = new URLSearchParams(params)
    query.set('page', String(next))
    return `?${query}`
  }
  function reload() {
    setSessions(null)
    setError(null)
    setAttempt(n => n + 1)
  }

  useEffect(() => {
    let cancelled = false // ignore a reply that arrives after leaving the page
    listSessions(token, offset)
      .then((rows) => {
        if (!cancelled) setSessions(rows)
      })
      .catch((err: unknown) => {
        if (cancelled || handleAuthError(err, token)) return
        setError(err instanceof ApiError ? err.message : 'Sessions could not be loaded.')
      })
    return () => {
      cancelled = true
    }
  }, [token, handleAuthError, offset, attempt])

  return (
    <PanelLayout
      actions={
        <PanelUserBar>
          <Link to="/panel/discover" className="text-sm font-medium text-ink underline underline-offset-4">
            Compare applications
          </Link>
          <Link to="/panel/candidates" className="text-sm font-medium text-ink underline underline-offset-4">
            Sort candidates
          </Link>
        </PanelUserBar>
      }
    >
      <div className="space-y-8">
        <div className="space-y-2">
          <Eyebrow>Panel review</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Interview sessions
          </h1>
        </div>

        {error ? (
          <div className="space-y-3">
            <ErrorNotice message={error} tone="panel" />
            <button type="button" className={navStyle} onClick={reload}>Try again</button>
          </div>
        ) : null}
        {sessions === null && error === null ? (
          <div role="status"><span className="sr-only">Loading sessions</span><Skeleton className="h-40 w-full" /></div>
        ) : null}
        {sessions !== null ? (
          <div className="flex flex-wrap items-center justify-between gap-4">
            {rows.length > 0 ? (
              <label className="flex min-h-10 items-center gap-2 text-sm">
                <input type="checkbox" checked={reviewOnly} className="size-4"
                  onChange={() => {
                    const query = new URLSearchParams(params)
                    if (reviewOnly) query.delete('filter')
                    else query.set('filter', 'review')
                    setParams(query, { replace: true })
                  }}
                />
                Only flagged sessions on this page ({flagged.length})
              </label>
            ) : null}
            <nav aria-label="Session pages" className="flex flex-wrap items-center gap-3 text-sm">
              {page > 1 ? <Link className={navStyle} to={pageLink(1)}>Newest</Link> : null}
              {page > 2 ? <Link className={navStyle} to={pageLink(page - 1)}>Newer</Link> : null}
              <span aria-current="page">Page {page}</span>
              {sessions.length > PAGE_SIZE ? <Link className={navStyle} to={pageLink(page + 1)}>Older</Link> : null}
              <button type="button" className={navStyle} onClick={reload}>Refresh</button>
            </nav>
          </div>
        ) : null}
        {sessions !== null && sessions.length === 0 ? (
          <p className="text-ink-muted">{page === 1 ? 'No interviews yet for your assigned positions. If you expected applications, check your assignments with the panel administrator.' : 'No sessions on this page. Return to the newest sessions.'}</p>
        ) : null}

        {reviewOnly && rows.length > 0 && !visible.length ? (
          <p role="status">No flagged sessions on this page. Clear the filter to see all sessions here.</p>
        ) : null}
        {visible.length > 0 ? (
          <div role="region" aria-label="Interview sessions" tabIndex={0} className="overflow-x-auto rounded-md border border-hairline bg-surface">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-hairline">
                <tr className="font-mono text-xs tracking-[0.08em] text-ink-muted uppercase">
                  <th scope="col" className="px-4 py-3 font-medium">Started</th>
                  <th scope="col" className="px-4 py-3 font-medium">Candidate</th>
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
                {visible.map((s) => (
                  <tr key={s.session_id} className="border-b border-hairline last:border-0">
                    <td className="px-4 py-3">{dateFormat.format(new Date(s.created_at))}</td>
                    <td className="px-4 py-3">
                      {s.candidate_name ? (
                        <>
                          <span className="block font-medium text-ink">{s.candidate_name}</span>
                          <span className="text-xs text-ink-muted">{s.job_title}</span>
                        </>
                      ) : (
                        <span className="text-ink-muted">Not recorded</span>
                      )}
                    </td>
                    <td className="px-4 py-3 uppercase">{s.role}</td>
                    <td className="px-4 py-3 font-mono">
                      {s.questions_answered} / {s.num_questions}
                      {s.questions_scoring > 0 ? (
                        <span className="block text-xs text-ink-muted">{s.questions_scoring} being scored</span>
                      ) : null}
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
                      <Link
                        to={`/panel/${s.session_id}?review=first`}
                        className="mt-2 block whitespace-nowrap text-sm text-ink underline underline-offset-4"
                      >
                        Score first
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
