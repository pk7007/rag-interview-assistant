import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError, listJobs, searchAnswers } from '@/api/client'
import type { AnswerHit, Job, Role } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { PanelUserBar, usePanel } from '@/panel/PanelAuth'
import { PANEL_BANNER } from './ReportPage'

const ROLES: Role[] = ['backend', 'data', 'ml']
const SELECT = 'h-10 w-full rounded-sm border border-input-border bg-surface px-2.5 text-base md:text-sm'

function AiScore({ hit }: { hit: AnswerHit }) {
  if (hit.scoring) return <span className="text-ink-muted">being scored</span>
  if (hit.question_score === null) return <span className="text-ink-muted">left to the panel</span>
  return <>{hit.question_score} / 5</>
}

/**
 * Panel: search every candidate's (masked) answers for a skill or topic.
 * Results are ordered by how well they match the search, never by AI score: the AI score is
 * shown next to each answer as a note, and the panel decides (PRODUCT.md principle 2).
 */
export function PanelSearchPage() {
  const { token, handleAuthError } = usePanel()
  const [query, setQuery] = useState('')
  const [role, setRole] = useState<Role | ''>('')
  const [reqId, setReqId] = useState('')
  const [reviewOnly, setReviewOnly] = useState(false)
  const [jobs, setJobs] = useState<Job[]>([])
  const [hits, setHits] = useState<AnswerHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    listJobs()
      .then((rows) => {
        if (!cancelled) setJobs(rows)
      })
      .catch(() => {
        // The position filter is optional; without the list the search still works.
      })
    return () => {
      cancelled = true
    }
  }, [])

  async function onSearch(event: FormEvent) {
    event.preventDefault()
    if (searching) return
    if (query.trim() === '') {
      setError('Type what you are looking for, for example "idempotency key".')
      return
    }
    setSearching(true)
    setError(null)
    try {
      const rows = await searchAnswers(token, {
        q: query.trim(),
        role: role || undefined,
        reqId: reqId || undefined,
        needsReview: reviewOnly ? true : undefined,
      })
      setHits(rows)
    } catch (err) {
      if (handleAuthError(err, token)) return
      setHits(null) // old results would look like they belong to this search
      setError(err instanceof ApiError ? err.message : 'The search could not be run.')
    } finally {
      setSearching(false)
    }
  }

  return (
    <PanelLayout
      actions={
        <PanelUserBar>
          <Link to="/panel" className="text-sm font-medium text-ink underline underline-offset-4">
            All sessions
          </Link>
        </PanelUserBar>
      }
    >
      <div className="space-y-8">
        <div className="space-y-2">
          <Eyebrow>Panel review</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Search answers
          </h1>
          <p className="max-w-[70ch] text-ink-muted">
            Find what candidates said about a skill or topic. Results are ordered by how well they
            match your search, not by AI score.
          </p>
        </div>

        <p className="border-l-2 border-ink bg-surface px-4 py-3 text-sm font-medium text-ink">
          {PANEL_BANNER}
        </p>

        <form onSubmit={onSearch} className="space-y-4" role="search" aria-label="Answers">
          <div className="space-y-2">
            <Label htmlFor="answer-query">Search candidates&apos; answers</Label>
            <Input
              id="answer-query"
              value={query}
              maxLength={200}
              placeholder="e.g. idempotency key"
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label htmlFor="answer-role">Role</Label>
              <select id="answer-role" value={role} onChange={(e) => setRole(e.target.value as Role | '')} className={SELECT}>
                <option value="">All roles</option>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r.toUpperCase()}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="answer-position">Position</Label>
              <select id="answer-position" value={reqId} onChange={(e) => setReqId(e.target.value)} className={SELECT}>
                <option value="">All positions</option>
                {jobs.map((j) => (
                  <option key={j.req_id} value={j.req_id}>
                    {j.title}
                  </option>
                ))}
              </select>
            </div>
            <label className="flex items-center gap-2 self-end pb-2 text-sm text-ink">
              <input type="checkbox" checked={reviewOnly} onChange={(e) => setReviewOnly(e.target.checked)} />
              Only answers that need review
            </label>
          </div>
          <Button type="submit" aria-disabled={searching || undefined}>
            {searching ? 'Searching…' : 'Search'}
          </Button>
        </form>

        {error ? <ErrorNotice message={error} tone="panel" /> : null}
        <p role="status" className="text-sm text-ink-muted">
          {searching ? 'Searching…' : hits === null ? '' : `${hits.length} answer${hits.length === 1 ? '' : 's'} found`}
        </p>
        {searching ? <Skeleton className="h-40 w-full" /> : null}
        {!searching && hits !== null && hits.length === 0 ? (
          <p className="text-ink-muted">No answers match. Try other words or fewer filters.</p>
        ) : null}

        {!searching && hits !== null && hits.length > 0 ? (
          <ol className="space-y-4">
            {hits.map((hit) => (
              <li
                key={`${hit.session_id}-${hit.position}`}
                className="space-y-3 rounded-md border border-hairline bg-surface px-5 py-4"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-medium text-ink">
                    {hit.candidate_name ?? 'Name not recorded'}
                    <span className="ml-2 text-sm font-normal text-ink-muted">
                      {hit.job_title ?? hit.role.toUpperCase()}
                    </span>
                  </p>
                  <p className="font-mono text-sm text-ink">
                    AI score: <AiScore hit={hit} />
                  </p>
                </div>
                <p className="text-sm text-ink">
                  <span className="font-mono text-xs text-ink-muted">Q{hit.position} · {hit.topic.replaceAll('_', ' ')}</span>{' '}
                  {hit.question}
                </p>
                <p className="max-w-[80ch] text-sm text-ink-muted">{hit.snippet}</p>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {hit.needs_human_review ? (
                    <span className="inline-flex items-center rounded-sm bg-review-tint px-2 py-0.5 font-mono text-[0.7rem] font-medium tracking-[0.06em] text-review uppercase">
                      Needs review
                    </span>
                  ) : (
                    <span />
                  )}
                  <Link
                    to={`/panel/${hit.session_id}`}
                    className="text-sm font-medium text-ink underline underline-offset-4"
                  >
                    Open report
                  </Link>
                </div>
              </li>
            ))}
          </ol>
        ) : null}
      </div>
    </PanelLayout>
  )
}
