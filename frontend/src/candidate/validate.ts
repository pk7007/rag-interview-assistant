import { EXPERIENCE_OPTIONS, type CandidateIn, type Experience } from '@/api/types'

// The same rules as CandidateIn in app/jobs.py, checked here first so the candidate sees a
// clear message next to the field. The backend still checks everything again.

export type FormValues = Record<keyof CandidateIn, string>
export type FormErrors = Partial<Record<keyof CandidateIn, string>>

export const EMPTY_FORM: FormValues = {
  first_name: '',
  last_name: '',
  email: '',
  phone: '',
  experience: '',
  message: '',
}

const NAME = { test: (s: string) => s.length <= 50 && !/[<>]/.test(s) && [...s].every((c) => c >= ' ') }
const EMAIL = /^[^@\s<>]+@[^@\s<>]+\.[A-Za-z]{2,}$/
const PHONE = /^\+?[0-9][0-9 ()-]{6,19}$/
export const MAX_MESSAGE = 1000

export function validate(values: FormValues): FormErrors {
  const v: FormValues = {
    first_name: values.first_name.trim(),
    last_name: values.last_name.trim(),
    email: values.email.trim(),
    phone: values.phone.trim(),
    experience: values.experience.trim(),
    message: values.message.trim(),
  }
  const errors: FormErrors = {}
  if (!v.first_name) errors.first_name = 'Enter your first name.'
  else if (!NAME.test(v.first_name)) errors.first_name = 'Use up to 50 characters, without < or >.'
  if (!v.last_name) errors.last_name = 'Enter your last name.'
  else if (!NAME.test(v.last_name)) errors.last_name = 'Use up to 50 characters, without < or >.'
  if (!v.email) errors.email = 'Enter your email address.'
  else if (v.email.length > 254 || !EMAIL.test(v.email)) errors.email = 'Enter an email like name@example.com.'
  if (!v.phone) errors.phone = 'Enter a contact number.'
  else if (!PHONE.test(v.phone)) errors.phone = 'Use digits, spaces, brackets or dashes, for example +91 90000 00000.'
  if (!isExperience(v.experience)) errors.experience = 'Choose your experience.'
  if (!v.message) errors.message = 'Write a short message to the panel.'
  else if (v.message.length > MAX_MESSAGE) errors.message = `Keep the message under ${MAX_MESSAGE} characters.`
  return errors
}

function isExperience(value: string): value is Experience {
  return EXPERIENCE_OPTIONS.some((o) => o === value)
}

/** Trimmed values as the API expects them, or null if the form is not valid yet. */
export function toCandidate(values: FormValues): CandidateIn | null {
  const experience = values.experience.trim()
  if (Object.keys(validate(values)).length > 0 || !isExperience(experience)) return null
  return {
    first_name: values.first_name.trim(),
    last_name: values.last_name.trim(),
    email: values.email.trim(),
    phone: values.phone.trim(),
    experience,
    message: values.message.trim(),
  }
}

// ---- the CV file (app/cv.py checks it again, by its content) -----------------------------------

export const MAX_CV_BYTES = 2 * 1024 * 1024 // 2 MB, as MAX_CV_BYTES in app/cv.py
/** For the file picker's filter. The server decides by content, not by this list. */
export const CV_ACCEPT =
  '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document'

/** An error message for the chosen CV, or undefined when it looks fine. */
export function validateCv(file: File | null): string | undefined {
  if (file === null) return 'Upload your CV as a PDF or Word (.docx) file.'
  const name = file.name.toLowerCase()
  if (!name.endsWith('.pdf') && !name.endsWith('.docx')) return 'Choose a PDF or Word (.docx) file.'
  if (file.size === 0) return 'This file is empty. Choose another one.'
  if (file.size > MAX_CV_BYTES) return 'Choose a file of 2 MB or less.'
  return undefined
}
