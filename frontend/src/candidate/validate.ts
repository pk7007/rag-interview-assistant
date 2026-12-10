import { EXPERIENCE_OPTIONS, type CandidateIn } from '@/api/types'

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
  const v = Object.fromEntries(Object.entries(values).map(([k, s]) => [k, s.trim()])) as FormValues
  const errors: FormErrors = {}
  if (!v.first_name) errors.first_name = 'Enter your first name.'
  else if (!NAME.test(v.first_name)) errors.first_name = 'Use up to 50 characters, without < or >.'
  if (!v.last_name) errors.last_name = 'Enter your last name.'
  else if (!NAME.test(v.last_name)) errors.last_name = 'Use up to 50 characters, without < or >.'
  if (!v.email) errors.email = 'Enter your email address.'
  else if (v.email.length > 254 || !EMAIL.test(v.email)) errors.email = 'Enter an email like name@example.com.'
  if (!v.phone) errors.phone = 'Enter a contact number.'
  else if (!PHONE.test(v.phone)) errors.phone = 'Use digits, spaces, brackets or dashes, for example +91 90000 00000.'
  if (!EXPERIENCE_OPTIONS.some((o) => o === v.experience)) errors.experience = 'Choose your experience.'
  if (!v.message) errors.message = 'Write a short message to the panel.'
  else if (v.message.length > MAX_MESSAGE) errors.message = `Keep the message under ${MAX_MESSAGE} characters.`
  return errors
}

/** Trimmed values as the API expects them. Call only when validate() returned no errors. */
export function toCandidate(values: FormValues): CandidateIn {
  const v = Object.fromEntries(Object.entries(values).map(([k, s]) => [k, s.trim()]))
  return v as unknown as CandidateIn
}
