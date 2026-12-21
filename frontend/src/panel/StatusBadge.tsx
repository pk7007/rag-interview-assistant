import type { GroundingStatus } from '@/api/types'
import { cn } from '@/lib/utils'

const LABELS: Record<GroundingStatus, string> = {
  accepted: 'Accepted',
  unknown_rubric_id: 'Unknown rubric id',
  quote_not_found: 'Quote not found',
  no_evidence: 'No evidence',
  duplicate: 'Duplicate',
  missing: 'Not scored',
}

const HELP: Record<GroundingStatus, string> = {
  accepted: 'Any quotes match the answer. A zero can pass without quotes. Check whether the evidence supports the score.',
  unknown_rubric_id: 'The AI used a rubric id that was not retrieved for this question.',
  quote_not_found: 'A quoted phrase is not in the masked answer, or is under 3 words.',
  no_evidence: 'A score above 0 was given without any quote.',
  duplicate: 'The AI scored this rubric item twice; only the first is kept.',
  missing: 'The AI did not score this rubric item (or scoring failed).',
}

/** Grounding status as text plus colour: emerald for accepted, amber for every flag. */
export function StatusBadge({ status }: { status: GroundingStatus }) {
  return (
    <span
      title={HELP[status]}
      className={cn(
        'inline-flex items-center rounded-sm px-2 py-0.5 font-mono text-[0.7rem] font-medium tracking-[0.06em] uppercase',
        status === 'accepted' ? 'bg-accepted-tint text-accepted' : 'bg-review-tint text-review',
      )}
    >
      {LABELS[status]}
    </span>
  )
}
