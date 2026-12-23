import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { ApiError, getReport } from '@/api/client'
import type { PanelScore, SessionReport } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { CandidateDetails } from '@/panel/CandidateDetails'
import { Skeleton } from '@/components/ui/skeleton'
import { PanelUserBar, usePanel } from '@/panel/PanelAuth'
import { QuestionAudit } from '@/panel/QuestionAudit'
import { ReviewHistory } from '@/panel/ReviewHistory'

export const PANEL_BANNER = 'AI notes are evidence-grounded suggestions. Human panel decides.'

// While answers are still being scored in the background, fetch the report again this often.
export const REFRESH_MS = 10_000
const MAX_REFRESH_RETRIES = 3

/** Replace the signed-in panelist's own score for one rubric item (others stay as they are). */
function withMyScore(
  report: SessionReport,
  rubricId: string,
  score: number | null,
  me: string,
): SessionReport {
  const questions = report.questions.map((q) => {
    if (!q.items.some((i) => i.rubric_id === rubricId)) return q
    const others = q.human_scores.filter((h) => !(h.mine && h.rubric_id === rubricId))
    const mine: PanelScore[] = score === null ? [] : [{ rubric_id: rubricId, panelist: me, score, mine: true }]
    return { ...q, human_scores: [...others, ...mine] }
  })
  const scoredItems = new Set(questions.flatMap((q) => q.human_scores.map((h) => h.rubric_id)))
  return { ...report, questions, summary: { ...report.summary, human_scored_items: scoredItems.size } }
}

/** Panel report for one session: summary, then one audit card per question. */
export function ReportPage() {
  const { sessionId = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const independent = params.get('review') === 'first'
  const { token, panelist, handleAuthError } = usePanel()
  const [report, setReport] = useState<SessionReport | null>(null)
  const [error, setError] = useState<{ message: string; retrying: boolean } | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)

  useEffect(() => {
    let cancelled = false // ignore a reply that arrives after leaving the page
    let timer: number | undefined
    // Schedule only after a reply so two polls never overlap.
    async function load(failures = 0) {
      try {
        const r = await getReport(sessionId, token)
        if (cancelled) return
        setReport(r)
        setError(null)
        if (r.summary.questions_scoring > 0) timer = window.setTimeout(load, REFRESH_MS)
      } catch (err) {
        if (cancelled || handleAuthError(err, token)) return
        const transient = err instanceof ApiError && (err.status === 0 || err.status >= 500)
        const retrying = transient && failures < MAX_REFRESH_RETRIES
        const message = err instanceof ApiError ? err.message : 'The report could not be loaded.'
        setError({ message, retrying })
        if (retrying) timer = window.setTimeout(() => load(failures + 1), REFRESH_MS)
      }
    }
    void load()
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [sessionId, token, handleAuthError, refreshTick])

  const stillScoring = (report?.summary.questions_scoring ?? 0) > 0
  const scoringNote = stillScoring && !error
    ? `${report?.summary.questions_scoring} answer${report?.summary.questions_scoring === 1 ? ' is' : 's are'} still being scored by the AI. This report updates by itself.`
    : ''

  const s = report?.summary
  const available = report?.questions.flatMap(q => q.scoring ? [] :
    q.items.filter(i => i.criterion !== null && i.status !== 'duplicate')) ?? []
  const mine = new Set(report?.questions.flatMap(q =>
    q.human_scores.filter(h => h.mine).map(h => h.rubric_id)))
  const stats: Array<[string, string]> = s
    ? [
        ['Answered', `${s.questions_answered} / ${s.questions_planned}`],
        ['Accepted items', String(s.accepted_items)],
        ['Flagged items', String(s.flagged_items)],
        ['Questions for review', String(s.questions_needing_review)],
        ['Items scored by the panel', String(s.human_scored_items)],
      ]
    : []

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
          <Eyebrow>Panel report · {report ? report.role.toUpperCase() : '…'}</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Interview report
          </h1>
          <p className="font-mono text-xs text-ink-muted">Session {sessionId}</p>
        </div>

        <p className="border-l-2 border-ink bg-surface px-4 py-3 text-sm font-medium text-ink">
          {PANEL_BANNER}
        </p>

        {error ? (
          <>
            <ErrorNotice message={error.message} tone="panel" />
            {error.retrying ? (
              <p role="status">Retrying automatically. Any visible scores may be out of date.</p>
            ) : (
              <button className="underline" onClick={() => setRefreshTick((t) => t + 1)}>
                Reload report
              </button>
            )}
          </>
        ) : null}
        {/* Always in the page, so screen readers announce the note when it first appears */}
        <p role="status" className="max-w-[80ch] text-sm text-ink empty:hidden">
          {scoringNote}
        </p>
        {report === null && error === null ? <Skeleton className="h-64 w-full" /> : null}

        {report !== null ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-hairline bg-surface p-4">
              <div>
                <p className="font-medium">
                  Your scores · {available.filter(i => mine.has(i.rubric_id)).length} of {available.length} available criteria
                </p>
                <p className="text-sm text-ink-muted">
                  {independent
                    ? 'Candidate details, AI feedback and other panel scores are hidden in this view.'
                    : 'Choose Score first to review the masked answer and rubric on their own.'}
                </p>
              </div>
              <button type="button" className="rounded-md border border-ink px-4 py-2 font-medium"
                onClick={() => setParams(independent ? {} : { review: 'first' }, { replace: true })}>
                {independent ? 'Reveal full report' : 'Score first'}
              </button>
            </div>
            {!independent && report.candidate ? <CandidateDetails sessionId={sessionId} candidate={report.candidate} /> : null}
            {!independent && <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-hairline bg-hairline sm:grid-cols-5">
              {stats.map(([label, value]) => (
                <div key={label} className="space-y-1 bg-surface px-4 py-3">
                  <dt className="font-mono text-[0.7rem] tracking-[0.08em] text-ink-muted uppercase">{label}</dt>
                  <dd className="font-mono text-xl text-ink">{value}</dd>
                </div>
              ))}
            </dl>}
            {!independent && <p className="max-w-[80ch] text-sm text-ink-muted">{report.notice}</p>}
            {!independent && <ReviewHistory sessionId={sessionId} />}
            {report.questions.length === 0 ? (
              <p className="text-ink-muted">No questions were asked in this session yet.</p>
            ) : (
              report.questions.map((q) => (
                <QuestionAudit
                  key={q.position}
                  sessionId={sessionId}
                  question={q}
                  independent={independent}
                  onRefresh={() => setRefreshTick(t => t + 1)}
                  onHumanScore={(rubricId, score) => {
                    setReport((current) =>
                      current ? withMyScore(current, rubricId, score, panelist.display_name) : current,
                    )
                    // A poll already on its way predates this score: fetch again so it cannot undo it.
                    if (stillScoring || score === null) setRefreshTick((t) => t + 1)
                  }}
                />
              ))
            )}
          </>
        ) : null}
      </div>
    </PanelLayout>
  )
}
