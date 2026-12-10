import { describe, expect, it } from 'vitest'
import { formatSize } from '@/lib/size'
import { MAX_CV_BYTES, validateCv } from './validate'

const file = (name: string, size: number) => new File(['x'.repeat(size)], name)

describe('validateCv', () => {
  it('accepts a PDF or .docx of up to 2 MB, any letter case', () => {
    expect(validateCv(file('cv.pdf', 10))).toBeUndefined()
    expect(validateCv(file('CV.PDF', 10))).toBeUndefined()
    expect(validateCv(file('cv.docx', MAX_CV_BYTES))).toBeUndefined()
  })

  it('refuses a missing, empty, wrong-type or too-big file', () => {
    expect(validateCv(null)).toMatch(/Upload your CV/)
    expect(validateCv(file('cv.pdf', 0))).toMatch(/empty/)
    expect(validateCv(file('cv.doc', 10))).toMatch(/PDF or Word/)
    expect(validateCv(file('cv.pdf.exe', 10))).toMatch(/PDF or Word/)
    expect(validateCv(file('cv.pdf', MAX_CV_BYTES + 1))).toMatch(/2 MB or less/)
  })
})

describe('formatSize', () => {
  it('shows KB below 1 MB and MB above', () => {
    expect(formatSize(10)).toBe('1 KB')
    expect(formatSize(86_016)).toBe('84 KB')
    expect(formatSize(1_468_006)).toBe('1.4 MB')
  })
})
