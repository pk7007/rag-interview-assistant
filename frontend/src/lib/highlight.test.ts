import { describe, expect, it } from 'vitest'
import { findQuoteRanges, segmentText, splitPlaceholders, stripQuoteEdges } from './highlight'

const ANSWER = 'INNER JOIN keeps only matching rows.\nLEFT  JOIN keeps all left rows.'

describe('findQuoteRanges', () => {
  it('requires boundaries beside non-ASCII letters', () => {
    const text = 'évalid for clients, valid for clientsβ, valid for clients'
    expect(findQuoteRanges(text, ['valid for clients'])).toEqual([[text.lastIndexOf('valid'), text.length]])
  })

  it('preserves source offsets through composition, expansion and punctuation', () => {
    const source = 'Cafe\u0301—Straße   oﬃce “hours”'
    const text = '🎯 ' + source + '!'
    expect(findQuoteRanges(text, ['CAFÉ-STRASSE office "hours"'])).toEqual([[3, text.length - 1]])
  })

  it('ignores case and whitespace, like the backend grounding check', () => {
    const [range] = findQuoteRanges(ANSWER, ['left join keeps all'])
    expect(range).toBeDefined()
    expect(ANSWER.slice(...range!)).toBe('LEFT  JOIN keeps all')
  })

  it('skips quotes under three words', () => {
    expect(findQuoteRanges(ANSWER, ['matching rows'])).toEqual([])
  })

  it('treats regex characters in a quote as plain text', () => {
    const text = 'use a.* b (c) here'
    expect(findQuoteRanges(text, ['a.* b (c)'])).toEqual([[4, 13]])
    expect(findQuoteRanges('use aXX b c here', ['a.* b (c)'])).toEqual([])
  })

  it('ignores empty and whitespace-only quotes', () => {
    expect(findQuoteRanges(ANSWER, [])).toEqual([])
    expect(findQuoteRanges(ANSWER, ['', '   \n '])).toEqual([])
  })

  it('matches non-ASCII text without case', () => {
    const text = 'Die Straße führt zum Café am Fluss.'
    const ranges = findQuoteRanges(text, ['zum CAFÉ am'])
    expect(ranges).toHaveLength(1)
    expect(text.slice(...ranges[0]!)).toBe('zum Café am')
  })

  it('merges overlapping quotes', () => {
    expect(findQuoteRanges(ANSWER, ['keeps only matching', 'only matching rows'])).toEqual([[11, 35]])
  })

  it('highlights a quote that differs only by wrapping marks or end punctuation', () => {
    for (const quote of ["'keeps only matching rows'", '"keeps only matching rows".', 'INNER JOIN keeps only matching rows,']) {
      const [range] = findQuoteRanges(ANSWER, [quote])
      expect(range, quote).toBeDefined()
      expect(ANSWER.slice(...range!)).toMatch(/keeps only matching rows$/)
    }
  })

  it('does not highlight an altered quote after stripping its edges', () => {
    expect(findQuoteRanges(ANSWER, ["'keeps only the matching rows'"])).toEqual([])
    expect(findQuoteRanges(ANSWER, ["'matching rows.'"])).toEqual([])
    expect(findQuoteRanges(ANSWER, ["'keeps only matching rows"])).toEqual([])
  })

  it('does not let a stripped quote end inside a number or a word', () => {
    expect(findQuoteRanges('the p99 latency is 2.5 ms', ["'p99 latency is 2.'"])).toEqual([])
    expect(findQuoteRanges('safe for production-grade work', ['safe for production.'])).toEqual([])
    expect(findQuoteRanges('latency is 2. Then', ["'p99 latency is 2.'", "'latency is 2.'"]))
      .toEqual([[0, 12]])
    expect(findQuoteRanges('keeps all rows and drops rows', ['"keeps all rows" and "drops rows"']))
      .toEqual([])
  })
})

describe('stripQuoteEdges', () => {
  it('matches the backend rules', () => {
    expect(stripQuoteEdges("'keeps only rows'")).toBe('keeps only rows')
    expect(stripQuoteEdges('"keeps rows."')).toBe('keeps rows')
    expect(stripQuoteEdges('"keeps rows".')).toBe('keeps rows')
    expect(stripQuoteEdges("the users'")).toBe("the users'")
    expect(stripQuoteEdges("'lone opening")).toBe("'lone opening")
    expect(stripQuoteEdges('rows. left join')).toBe('rows. left join')
    expect(stripQuoteEdges('"a" and "b"')).toBe('"a" and "b"')
    expect(stripQuoteEdges("'don't block the loop'")).toBe("don't block the loop")
  })
})

describe('segmentText', () => {
  it('splits text into plain and highlighted parts in order', () => {
    const parts = segmentText('a b c d e', ['b c d'])
    expect(parts).toEqual([
      { text: 'a ', highlighted: false },
      { text: 'b c d', highlighted: true },
      { text: ' e', highlighted: false },
    ])
  })
})

describe('splitPlaceholders', () => {
  it('finds masking placeholders', () => {
    expect(splitPlaceholders('I am <PERSON_1> from <COLLEGE_2>.')).toEqual([
      { text: 'I am ', placeholder: false },
      { text: '<PERSON_1>', placeholder: true },
      { text: ' from ', placeholder: false },
      { text: '<COLLEGE_2>', placeholder: true },
      { text: '.', placeholder: false },
    ])
  })
})
