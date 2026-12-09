// Find evidence quotes inside a masked answer, the same way the backend's grounding check does:
// whitespace and letter case are ignored, and a quote needs at least 3 words.
// The result is plain data (text pieces + a flag). React renders it as text nodes, so nothing
// from an answer is ever interpreted as HTML.

export const MIN_QUOTE_WORDS = 3

export interface Segment {
  text: string
  highlighted: boolean
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** [start, end) ranges where any quote occurs, sorted and merged. */
export function findQuoteRanges(text: string, quotes: readonly string[]): Array<[number, number]> {
  const ranges: Array<[number, number]> = []
  for (const quote of quotes) {
    const words = quote.trim().split(/\s+/).filter(Boolean)
    if (words.length < MIN_QUOTE_WORDS) continue
    const pattern = new RegExp(words.map(escapeRegExp).join('\\s+'), 'giu')
    for (const match of text.matchAll(pattern)) {
      ranges.push([match.index, match.index + match[0].length])
    }
  }
  ranges.sort((a, b) => a[0] - b[0])
  const merged: Array<[number, number]> = []
  for (const [start, end] of ranges) {
    const last = merged.at(-1)
    if (last && start <= last[1]) last[1] = Math.max(last[1], end)
    else merged.push([start, end])
  }
  return merged
}

/** The text cut into highlighted and plain pieces, in order. */
export function segmentText(text: string, quotes: readonly string[]): Segment[] {
  const segments: Segment[] = []
  let cursor = 0
  for (const [start, end] of findQuoteRanges(text, quotes)) {
    if (start > cursor) segments.push({ text: text.slice(cursor, start), highlighted: false })
    segments.push({ text: text.slice(start, end), highlighted: true })
    cursor = end
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), highlighted: false })
  return segments
}

/** Split out masking placeholders such as <PERSON_1> so they can be shown as redactions. */
export function splitPlaceholders(text: string): Array<{ text: string; placeholder: boolean }> {
  return text
    .split(/(<[A-Z_]+_\d+>)/)
    .filter((part) => part !== '')
    .map((part) => ({ text: part, placeholder: /^<[A-Z_]+_\d+>$/.test(part) }))
}
