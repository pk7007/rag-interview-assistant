import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError, getReport } from '@/api/client'
import type { SessionReport } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePanelToken } from '@/panel/PanelToken'
import { QuestionAudit } from '@/panel/QuestionAudit'

export const PANEL_BANNER = 'AI notes are evidence-grounded suggestions. Human panel decides.'

function withHumanScore(report: SessionReport, rubricId: string, score: number | null): SessionReport {
  const questions = report.questions.map((q) => {
    if (!q.items.some((i) => i.rubric_id === rubricId)) return q
    const human_scores = { ...q.human_scores }
    if (score === null) delete human_scores[rubricId]
    else human_scores[rubricId] = score
    return { ...q, human_scores }
  })
  const human_scored_items = questions.reduce((n, q) => n + Object.keys(q.human_scores).length, 0)
  return { ...report, questions, summary: { ...report.summary, human_scored_items } }
}

/** Panel report for one session: summary, then one audit card per question. */
export function ReportPage() {
  const { sessionId = '' } = useParams()
  const { token, signOut } = usePanelToken()
  const [report, setReport] = useState<SessionReport | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false // ignore a reply that arrives after leaving the page
    getReport(sessionId, token)
      .then((r) => {
        if (!cancelled) setReport(r)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'The report could not be loaded.')
      })
    return () => {
      cancelled = true
    }
  }, [sessionId, token])

  const s = report?.summary
  const stats: Array<[string, string]> = s
    ? [
        ['Answered', `${s.questions_answered} / ${s.questions_planned}`],
        ['Accepted items', String(s.accepted_items)],
        ['Flagged items', String(s.flagged_items)],
        ['Questions for review', String(s.questions_needing_review)],
        ['Panel scores entered', String(s.human_scored_items)],
      ]
    : []

  return (
    <PanelLayout
      actions={
        <div className="flex items-center gap-3">
          <Link to="/panel" className="text-sm font-medium text-ink underline underline-offset-4">
            All sessions
          </Link>
          <Button variant="outline" onClick={signOut} className="h-9 rounded-sm border-input-border">
            Lock panel
          </Button>
        </div>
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

        {error ? <ErrorNotice message={error} tone="panel" /> : null}
        {report === null && error === null ? <Skeleton className="h-64 w-full" /> : null}

        {report !== null ? (
          <>
            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-hairline bg-hairline sm:grid-cols-5">
              {stats.map(([label, value]) => (
                <div key={label} className="space-y-1 bg-surface px-4 py-3">
                  <dt className="font-mono text-[0.7rem] tracking-[0.08em] text-ink-muted uppercase">{label}</dt>
                  <dd className="font-mono text-xl text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="max-w-[80ch] text-sm text-ink-muted">{report.notice}</p>
            {report.questions.length === 0 ? (
              <p className="text-ink-muted">No questions were asked in this session yet.</p>
            ) : (
              report.questions.map((q) => (
                <QuestionAudit
                  key={q.position}
                  sessionId={sessionId}
                  question={q}
                  token={token}
                  onHumanScore={(rubricId, score) =>
                    setReport((current) => (current ? withHumanScore(current, rubricId, score) : current))
                  }
                />
              ))
            )}
          </>
        ) : null}
      </div>
    </PanelLayout>
  )
}
