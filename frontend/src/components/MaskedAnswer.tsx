import { segmentText, splitPlaceholders } from '@/lib/highlight'

interface MaskedAnswerProps {
  text: string
  /** Quotes to highlight (only from ACCEPTED rubric items, see DESIGN.md). */
  quotes?: readonly string[]
}

/** A masked answer as text, with evidence quotes marked and <PERSON_1>-style redactions in mono. */
export function MaskedAnswer({ text, quotes = [] }: MaskedAnswerProps) {
  return (
    <p className="whitespace-pre-wrap text-base leading-relaxed text-ink">
      {segmentText(text, quotes).map((segment, i) => {
        const pieces = splitPlaceholders(segment.text).map((piece, j) =>
          piece.placeholder ? (
            <span
              key={j}
              className="rounded-sm bg-muted px-1 font-mono text-[0.85em] text-ink-muted"
              title="Masked personal detail"
            >
              {piece.text}
            </span>
          ) : (
            piece.text
          ),
        )
        return segment.highlighted ? (
          <mark
            key={i}
            className="rounded-sm bg-accepted-tint underline decoration-accepted decoration-2 underline-offset-4"
          >
            {pieces}
          </mark>
        ) : (
          <span key={i}>{pieces}</span>
        )
      })}
    </p>
  )
}
