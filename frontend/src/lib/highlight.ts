// Find evidence quotes inside a masked answer, the same way the backend's grounding check does:
// normalize for comparison but always return offsets in the original UTF-16 string.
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

// JavaScript has no casefold(). Fold one character at a time to avoid contextual
// Greek final sigma. Preserve dotless i and expand both forms of sharp s.
function foldCase(char: string): string {
  if (char === 'ı') return char
  if (char === 'ẞ') return 'ss'
  return char.toUpperCase().toLowerCase()
}

const graphemes = typeof Intl.Segmenter === 'function'
  ? new Intl.Segmenter('en', { granularity: 'grapheme' })
  : undefined

function* clusters(text: string) {
  if (graphemes) yield* graphemes.segment(text)
  else {
    for (const match of text.matchAll(/\P{M}\p{M}*|\p{M}+/gu)) {
      yield { segment: match[0], index: match.index }
    }
  }
}

function normalizeWithOffsets(text: string) {
  const starts: number[] = []
  const ends: number[] = []
  let normalized = ''
  // A composed accent may consume several code units, while a ligature expands.
  for (const { segment, index } of clusters(text)) {
    const plain = segment.normalize('NFKC').replace(/\p{Cf}/gu, '')
      .replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/[–—]/g, '-')
    for (const char of plain) {
      const space = /\p{White_Space}/u.test(char) || (char >= '\u001c' && char <= '\u001f')
      if (space && (!normalized || normalized.endsWith(' '))) continue
      const folded = space ? ' ' : foldCase(char)
      normalized += folded
      for (let i = 0; i < folded.length; i++) {
        starts.push(index)
        ends.push(index + segment.length)
      }
    }
  }
  return { normalized: normalized.trimEnd(), starts, ends }
}

const WRAPPING_QUOTES = ['"', "'", '`']
const TRAILING_PUNCTUATION = /[.,;:!?\u2026]+$/u

/** Like the backend's strip_quote_edges: drop quote marks wrapped around the whole quote and
 * punctuation at its end, repeatedly. A lone mark is kept ("the users'"), and so are double
 * quotes or backticks that do not wrap the whole quote ('"a" and "b"'). An apostrophe inside
 * single quotes is allowed ("'don't block'"). */
export function stripQuoteEdges(normalizedQuote: string): string {
  let q = normalizedQuote.trim()
  for (;;) {
    const before = q
    q = q.replace(TRAILING_PUNCTUATION, '').trimEnd()
    const mark = q[0] ?? ''
    const wraps = q.length >= 2 && mark === q.at(-1) && WRAPPING_QUOTES.includes(mark)
    if (wraps && (mark === "'" || !q.slice(1, -1).includes(mark))) {
      q = q.slice(1, -1).trim()
    }
    if (q === before) return q
  }
}

/** [start, end) ranges where any quote occurs, sorted and merged. */
export function findQuoteRanges(text: string, quotes: readonly string[]): Array<[number, number]> {
  if (quotes.length === 0) return []
  const { normalized, starts, ends } = normalizeWithOffsets(text)
  const ranges: Array<[number, number]> = []
  // Python's Unicode \w matches letters, numbers and underscores.
  const word = '[\\p{L}\\p{N}_]'
  // After stripping, the quote must also start after a space, an opening bracket or a quote
  // mark, and end at a space, the end, or punctuation followed by one ("is 2." never matches
  // "is 2.5"; "production." never matches "production-grade"). Same rule as the backend.
  const beforeStripped = '(?<![^\\s(\\[\'"`])'
  const afterStripped = '(?=$|\\s|[.,;:!?)\\]\'"`\u2026]+(?:\\s|$))'
  const find = (q: string, stripped = false): Array<[number, number]> | null => {
    if (q.split(' ').length < MIN_QUOTE_WORDS) return []
    const before = stripped ? beforeStripped : '(?<!' + word + ')'
    const after = stripped ? afterStripped : '(?!' + word + ')'
    let pattern: RegExp
    try { // lookbehind needs Safari 16.4+; an older engine shows the answer unhighlighted
      pattern = new RegExp(before + escapeRegExp(q) + after, 'gu')
    } catch {
      return null
    }
    return Array.from(normalized.matchAll(pattern), (match) =>
      [starts[match.index]!, ends[match.index + q.length - 1]!] as [number, number])
  }
  for (const quote of quotes) {
    const q = normalizeWithOffsets(quote).normalized
    let found = find(q)
    if (found === null) return []
    // Same second chance as the backend: wrapping quote marks and end punctuation forgiven.
    if (found.length === 0) {
      const stripped = stripQuoteEdges(q)
      if (stripped !== q) found = find(stripped, true)
    }
    if (found === null) return []
    ranges.push(...found)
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
