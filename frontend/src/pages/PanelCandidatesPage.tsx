import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, discoveryJobs, listCandidates, setShortlisted } from '@/api/client'
import type { CandidatePage, CandidateRow, CandidateSort, Job, RequirementResult, SortDirection } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { PanelUserBar, usePanel } from '@/panel/PanelAuth'

export const SORT_NOTICE =
  "Sorted by the AI's suggested scores on this job's requirements: candidates with more requirements scored come first, then by score. Flagged answers are not counted; incomplete candidates are listed after. The panel decides."

const SELECT = 'h-10 w-full rounded-sm border border-input-border bg-surface px-2.5 text-base md:text-sm'
const LINK = 'text-sm font-medium text-ink underline underline-offset-4'
const BADGE = 'inline-flex items-center rounded-sm px-2 py-0.5 font-mono text-[0.7rem] font-medium tracking-[0.06em] uppercase'

interface SortOption {
  value: CandidateSort
  label: string
  /** The two order choices, the default first. */
  orders: [[SortDirection, string], [SortDirection, string]]
}
const JD_SORT: SortOption = {
  value: 'jd_performance', label: 'JD performance (AI suggested)', orders: [['desc', 'Highest first'], ['asc', 'Lowest first']],
}
const SORTS: SortOption[] = [
  JD_SORT,
  { value: 'panel_score', label: 'Panel score', orders: [['desc', 'Highest first'], ['asc', 'Lowest first']] },
  { value: 'applied', label: 'Date applied', orders: [['desc', 'Newest first'], ['asc', 'Oldest first']] },
  { value: 'name', label: 'Name', orders: [['asc', 'A to Z'], ['desc', 'Z to A']] },
  { value: 'needs_review', label: 'Answers needing review', orders: [['desc', 'Most first'], ['asc', 'Fewest first']] },
]
const AFTER_HEADING: Partial<Record<CandidateSort, string>> = {
  jd_performance: 'JD performance incomplete',
  panel_score: 'No panel scores yet',
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function requirementText(r: RequirementResult): string {
  if (r.state === 'scored') return `${r.score} / 5`
  if (r.state === 'pending') return 'being scored'
  if (r.state === 'flagged') return 'needs human review, not counted'
  return 'not tested by a question of its own'
}

function CandidateItem({ row, busy, onToggle }: { row: CandidateRow; busy: boolean; onToggle: () => void }) {
  return (
    <li className="space-y-3 rounded-md border border-hairline bg-surface px-5 py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-medium text-ink">
          {row.candidate_name}
          <span className="ml-2 text-sm font-normal text-ink-muted">{row.experience}</span>
        </p>
        <p className="text-sm text-ink-muted">
          {row.status === 'completed' ? 'Interview finished' : 'Interview in progress'} · answered{' '}
          {row.questions_answered} of {row.num_questions}
        </p>
      </div>
      <dl className="grid gap-2 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-ink-muted">JD performance (AI suggested)</dt>
          <dd className="font-mono text-ink">
            {row.jd_score === null ? 'none yet' : `${row.jd_score} / 5`} · {row.jd_scored} of{' '}
            {plural(row.jd_total, 'requirement')} scored
          </dd>
          {row.jd_note ? <dd className="text-ink-muted">Incomplete: {row.jd_note}</dd> : null}
        </div>
        <div>
          <dt className="text-ink-muted">Panel average</dt>
          <dd className="font-mono text-ink">
            {row.panel_score === null
              ? 'none yet'
              : `${row.panel_score} / 5 · ${plural(row.panelists, 'panelist')}, ${plural(row.panel_items, 'item')}`}
          </dd>
        </div>
      </dl>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium text-ink">Requirement breakdown</summary>
        <ul className="mt-2 space-y-2">
          {row.requirements.map((r, i) => (
            <li key={`${i}-${r.requirement}`}>
              <span className="text-ink">{r.requirement}</span>
              <span className="font-mono text-ink"> · {requirementText(r)}</span>
              {r.question ? <span className="block text-ink-muted">Matched question: {r.question}</span> : null}
            </li>
          ))}
        </ul>
      </details>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {row.questions_needing_review > 0 ? (
            <span className={`${BADGE} bg-review-tint text-review`}>
              {plural(row.questions_needing_review, 'answer')} to review
            </span>
          ) : null}
          {row.questions_scoring > 0 ? (
            <span className={`${BADGE} bg-canvas text-ink-muted`}>{row.questions_scoring} being scored</span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {row.shortlisted ? <span className="text-sm text-ink">On your shortlist</span> : null}
          {/* A fixed name; aria-pressed carries the state, so the name never changes under focus. */}
          <Button variant="outline" aria-pressed={row.shortlisted} aria-disabled={busy || undefined}
            aria-label={`Shortlist ${row.candidate_name}`} onClick={() => { if (!busy) onToggle() }}>
            Shortlist
          </Button>
          <Link to={`/panel/${row.session_id}`} className={LINK} aria-label={`Open report for ${row.candidate_name}`}>
            Open report
          </Link>
        </div>
      </div>
    </li>
  )
}

/**
 * Panel: one position's candidates, sortable by the AI's suggested performance on the job
 * description's requirements. Only complete candidates are sorted; flagged answers never count;
 * everyone else is listed after with the reason. Nobody is hidden and the panel decides.
 */
export function PanelCandidatesPage() {
  const { token, handleAuthError } = usePanel()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [reqId, setReqId] = useState('')
  const [sort, setSort] = useState<CandidateSort>('jd_performance')
  const [direction, setDirection] = useState<SortDirection>('desc')
  const [page, setPage] = useState(1)
  const [reviewOnly, setReviewOnly] = useState(false)
  const [data, setData] = useState<CandidatePage | null>(null)
  const [loading, setLoading] = useState(false)
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [jobsAttempt, setJobsAttempt] = useState(0)
  const statusRef = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    discoveryJobs(token)
      .then((rows) => {
        if (cancelled) return
        setJobs(rows)
        setReqId((current) => current || rows[0]?.req_id || '')
      })
      .catch((err) => {
        if (!cancelled && !handleAuthError(err, token)) setError('Positions could not be loaded.')
      })
    return () => {
      cancelled = true
    }
  }, [token, handleAuthError, jobsAttempt])

  useEffect(() => {
    if (!reqId) return
    let cancelled = false
    setLoading(true)
    setError(null)
    listCandidates(token, { reqId, sort, direction, page, needsReview: reviewOnly })
      .then((result) => {
        if (!cancelled) setData(result)
      })
      .catch((err) => {
        if (cancelled || handleAuthError(err, token)) return
        setData(null) // old rows would look like they belong to these settings
        setError(err instanceof ApiError ? err.message : 'Candidates could not be loaded.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, handleAuthError, reqId, sort, direction, page, reviewOnly])

  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  useEffect(() => {
    // Fewer candidates than before (a filter, or someone purged): go to the last page that exists.
    if (data && !loading && page > pages) setPage(pages)
  }, [data, loading, page, pages])

  function goTo(next: number) {
    if (loading || next < 1 || next > pages) return
    setPage(next)
    statusRef.current?.focus() // the clicked button may vanish or go inactive; keep focus on the page
  }

  async function toggle(row: CandidateRow) {
    if (pending || loading || !data) return
    setPending(row.session_id)
    setError(null)
    try {
      const { selected } = await setShortlisted(token, row.session_id, !row.shortlisted)
      setData((current) => current && {
        ...current,
        rows: current.rows.map((r) => (r.session_id === row.session_id ? { ...r, shortlisted: selected } : r)),
      })
    } catch (err) {
      if (!handleAuthError(err, token)) setError(err instanceof ApiError ? err.message : 'Shortlist change failed.')
    } finally {
      setPending(null)
    }
  }

  const option = SORTS.find((s) => s.value === sort) ?? JD_SORT
  const current = data && data.req_id === reqId ? data : null // never show another position's list
  const sorted = current?.rows.filter((r) => !r.listed_after) ?? []
  const after = current?.rows.filter((r) => r.listed_after) ?? []
  const afterHeading = AFTER_HEADING[sort]
  const item = (row: CandidateRow) => (
    <CandidateItem key={row.session_id} row={row} busy={pending !== null || loading} onToggle={() => void toggle(row)} />
  )

  return (
    <PanelLayout actions={<PanelUserBar><Link to="/panel" className={LINK}>All sessions</Link></PanelUserBar>}>
      <div className="space-y-8">
        <div className="space-y-2">
          <Eyebrow>Panel review</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">Candidates</h1>
          <p className="max-w-[70ch] text-ink-muted">
            Everyone who applied for one position, with how their interview answers covered the job description.
          </p>
        </div>

        <p className="border-l-2 border-ink bg-surface px-4 py-3 text-sm font-medium text-ink">{SORT_NOTICE}</p>

        {jobs === null ? (
          error ? (
            <div className="space-y-3">
              <ErrorNotice message={error} tone="panel" />
              <Button variant="outline" onClick={() => setJobsAttempt((n) => n + 1)}>Try again</Button>
            </div>
          ) : <p role="status">Loading positions…</p>
        ) : jobs.length === 0 ? (
          <p>No positions are assigned to you. Ask your panel administrator to check your assignments.</p>
        ) : (
          <>
            <div className="grid gap-4 border-y border-hairline py-5 sm:grid-cols-3">
              <div className="space-y-2">
                <Label htmlFor="cand-position">Position</Label>
                <select id="cand-position" className={SELECT} value={reqId}
                  onChange={(e) => { setReqId(e.target.value); setData(null); setPage(1) }}>
                  {jobs.map((j) => <option key={j.req_id} value={j.req_id}>{j.title} · {j.req_id}</option>)}
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="cand-sort">Sort by</Label>
                <select id="cand-sort" className={SELECT} value={sort} onChange={(e) => {
                  const next = SORTS.find((s) => s.value === e.target.value)
                  if (!next) return
                  setSort(next.value)
                  setDirection(next.orders[0][0])
                  setPage(1)
                }}>
                  {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="cand-direction">Order</Label>
                <select id="cand-direction" className={SELECT} value={direction}
                  onChange={(e) => {
                    const next = option.orders.find(([d]) => d === e.target.value)
                    if (!next) return
                    setDirection(next[0])
                    setPage(1)
                  }}>
                  {option.orders.map(([d, label]) => <option key={d} value={d}>{label}</option>)}
                </select>
              </div>
              <label className="flex min-h-10 cursor-pointer items-center gap-2 text-sm text-ink sm:col-span-3">
                <input type="checkbox" checked={reviewOnly} onChange={(e) => { setReviewOnly(e.target.checked); setPage(1) }} />
                Only candidates with answers to review
              </label>
            </div>

            {current && current.requirements.length > 0 ? (
              <section aria-labelledby="jd-heading" className="space-y-2">
                <h2 id="jd-heading" className="text-[1.375rem] leading-snug font-semibold">This position&apos;s requirements</h2>
                <ul className="list-disc space-y-1 pl-5 text-sm text-ink">
                  {current.requirements.map((r, i) => <li key={`${i}-${r}`}>{r}</li>)}
                </ul>
              </section>
            ) : null}

            {error ? <ErrorNotice message={error} tone="panel" /> : null}
            <p ref={statusRef} tabIndex={-1} role="status" className="text-sm text-ink-muted">
              {loading ? 'Loading candidates…' : current ? `${plural(current.total, 'candidate')} · page ${current.page} of ${pages}` : ''}
            </p>
            {loading && !current ? <Skeleton className="h-40 w-full" /> : null}
            {current && current.total === 0 ? <p className="text-ink-muted">No candidates match these settings.</p> : null}

            <div aria-busy={loading || undefined} className="space-y-8">
              {sorted.length > 0 ? <ol aria-label="Candidates in sorted order" className="space-y-4">{sorted.map(item)}</ol> : null}
              {after.length > 0 ? (
                <section aria-labelledby={afterHeading ? 'after-heading' : undefined} className="space-y-4">
                  {afterHeading ? (
                    <div className="space-y-1">
                      <h2 id="after-heading" className="text-[1.375rem] leading-snug font-semibold">{afterHeading}</h2>
                      <p className="text-sm text-ink-muted">Not sorted by this score. Listed newest first.</p>
                    </div>
                  ) : null}
                  <ul aria-labelledby={afterHeading ? 'after-heading' : undefined} className="space-y-4">{after.map(item)}</ul>
                </section>
              ) : null}
            </div>

            {current && pages > 1 ? (
              <div className="flex items-center gap-3">
                <Button variant="outline" aria-disabled={loading || page <= 1 || undefined} onClick={() => goTo(page - 1)}>
                  Previous page
                </Button>
                <Button variant="outline" aria-disabled={loading || page >= pages || undefined} onClick={() => goTo(page + 1)}>
                  Next page
                </Button>
              </div>
            ) : null}
          </>
        )}
      </div>
    </PanelLayout>
  )
}
