import { useState } from 'react'
import type { PanelScore, QuestionReport } from '@/api/types'
import { Eyebrow } from '@/components/Layout'
import { MaskedAnswer } from '@/components/MaskedAnswer'
import { HumanScoreInput } from '@/panel/HumanScoreInput'
import { StatusBadge } from '@/panel/StatusBadge'
import { RetryScore } from '@/panel/RetryScore'

interface QuestionAuditProps {
  onRefresh: () => void
  independent?: boolean
  sessionId: string
  question: QuestionReport
  onHumanScore: (rubricId: string, score: number | null) => void
}

/** One question: the masked answer (left) next to its rubric items and evidence (right). */
export function QuestionAudit({ sessionId, question, onHumanScore, onRefresh, independent = false }: QuestionAuditProps) {
  const items = independent
    ? question.items.filter(i => i.criterion !== null && i.status !== 'duplicate')
        .sort((a, b) => a.rubric_id.localeCompare(b.rubric_id, 'en', { numeric: true }))
    : question.items
  // Hovering or focusing a rubric row highlights only that row's quotes in the answer.
  const [activeRubricId, setActiveRubricId] = useState<string | null>(null)
  const accepted = independent ? [] : question.items.filter((i) => i.accepted)
  const quotes = (activeRubricId === null
    ? accepted
    : accepted.filter((i) => i.rubric_id === activeRubricId)
  ).flatMap((i) => i.evidence_quotes)
  const headingId = `q${question.position}-heading`

  return (
    <section aria-labelledby={headingId} className="rounded-lg border border-hairline bg-surface">
      <header className="space-y-3 border-b border-hairline px-6 py-5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <Eyebrow as="span">Question {question.position}</Eyebrow>
          <Eyebrow as="span">{question.topic.replaceAll('_', ' ')}</Eyebrow>
          <Eyebrow as="span">Difficulty {question.difficulty}</Eyebrow>
          <span className="font-mono text-xs text-ink-muted">{question.qid}</span>
        </div>
        <h2 id={headingId} className="max-w-[65ch] text-[1.375rem] leading-[1.45] font-medium text-balance">
          {question.question}
        </h2>
        {!independent && <p className="font-mono text-sm text-ink">
          AI question score:{' '}
          {question.scoring ? (
            <span className="text-ink-muted">being scored by the AI</span>
          ) : question.question_score === null ? (
            <span className="text-ink-muted">none (left to the panel)</span>
          ) : (
            `${question.question_score} / 5`
          )}
        </p>}
        {!independent && !question.scoring && question.needs_human_review ? (
          <p className="text-sm text-review">
            <span className="font-medium">Needs human review.</span> {question.review_reason}
          </p>
        ) : null}
        {!independent && question.retry_version != null && question.human_scores.length === 0 && (
          <RetryScore key={question.retry_version} sessionId={sessionId} position={question.position}
            version={question.retry_version} onRefresh={onRefresh} />
        )}
      </header>

      <div className="grid gap-0 md:grid-cols-[7fr_5fr]">
        <div className="space-y-3 px-6 py-5 md:border-r md:border-hairline">
          <Eyebrow>Masked answer</Eyebrow>
          {question.masked_answer === null ? (
            <p className="text-ink-muted">Not answered.</p>
          ) : (
            <MaskedAnswer text={question.masked_answer} quotes={quotes} />
          )}
        </div>

        <div className="px-6 py-5">
          <Eyebrow>Rubric</Eyebrow>
          {question.scoring ? (
            <p className="mt-3 text-sm text-ink-muted">
              {independent
                ? 'Scoring in progress. The criteria appear here when it is done.'
                : 'The AI is still scoring this answer. Its notes appear here when it is done.'}
            </p>
          ) : items.length === 0 ? (
            <p className="mt-3 text-sm text-ink-muted">No rubric items were recorded.</p>
          ) : (
            <ol className="mt-1 divide-y divide-hairline">
              {items.map((item, index) => (
                <li
                  key={item.status === 'duplicate' ? `duplicate-${index}` : item.rubric_id}
                  className="space-y-2 py-4"
                  onMouseEnter={() => setActiveRubricId(item.rubric_id)}
                  onMouseLeave={() => setActiveRubricId(null)}
                  onFocus={() => setActiveRubricId(item.rubric_id)}
                  onBlur={() => setActiveRubricId(null)}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs text-ink-muted">{item.rubric_id}</span>
                    {!independent && <StatusBadge status={item.status} />}
                  </div>
                  <p className="text-sm text-ink">
                    {item.criterion ?? <span className="text-ink-muted">Not a rubric item of this question.</span>}
                  </p>
                  {!independent && <>{item.score === null ? (
                    <p className="text-sm text-ink-muted">No AI score</p>
                  ) : item.accepted ? (
                    <p className="font-mono text-sm">AI score: {item.score} / 5</p>
                  ) : (
                    <details className="text-sm text-ink-muted">
                      <summary className="cursor-pointer">AI score not accepted</summary>
                      <p>Model proposed {item.score} / 5. Excluded from scoring.</p>
                    </details>
                  )}
                  {item.evidence_quotes.length > 0 ? (
                    <ul className="space-y-1">
                      {item.evidence_quotes.map((quote, qi) => (
                        <li key={qi} className="border-l-2 border-hairline pl-3 text-sm text-ink-muted">
                          “{quote}”
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {item.rationale ? <p className="text-xs text-ink-muted">AI note: {item.rationale}</p> : null}
                  </>}
                  {item.criterion !== null && item.status !== 'duplicate' && question.answered ? (
                    <HumanScoreInput
                      sessionId={sessionId}
                      rubricId={item.rubric_id}
                      initial={
                        question.human_scores.find((h) => h.mine && h.rubric_id === item.rubric_id)?.score
                      }
                      onSaved={onHumanScore}
                    />
                  ) : null}
                  {!independent && <OtherPanelScores
                    scores={question.human_scores.filter((h) => !h.mine && h.rubric_id === item.rubric_id)}
                  />}
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </section>
  )
}

/** Other panelists' scores for one rubric item: read-only, so nobody edits someone else's. */
function OtherPanelScores({ scores }: { scores: PanelScore[] }) {
  if (scores.length === 0) return null
  return (
    <div className="space-y-1">
      <p className="text-xs text-ink-muted">Other panelists</p>
      <ul className="flex flex-wrap gap-x-4 gap-y-1">
        {scores.map((h, i) => (
          <li key={`${h.panelist}-${i}`} className="text-sm text-ink">
            {h.panelist} <span className="font-mono">{h.score} / 5</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
