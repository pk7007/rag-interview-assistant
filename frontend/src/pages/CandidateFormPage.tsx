import { CircleAlert } from 'lucide-react'
import { useEffect, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { EXPERIENCE_OPTIONS, type CandidateIn } from '@/api/types'
import { useApplication } from '@/candidate/application'
import { Stepper } from '@/candidate/Stepper'
import { useJob } from '@/candidate/useJob'
import {
  CV_ACCEPT,
  EMPTY_FORM,
  MAX_MESSAGE,
  toCandidate,
  validate,
  validateCv,
  type FormErrors,
  type FormValues,
} from '@/candidate/validate'
import { PositionLoadError } from '@/candidate/PositionLoadError'
import { CandidateLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { formatSize } from '@/lib/size'

type Field = keyof CandidateIn
const FIELD_ORDER: Array<Field | 'cv'> = ['first_name', 'last_name', 'email', 'phone', 'experience', 'message', 'cv']
const CONTROL =
  'h-10 rounded-sm border-input-border bg-surface aria-invalid:border-ink aria-invalid:ring-0'

/** A labelled field with its error underneath. Candidate mode: errors are ink plus an icon. */
function FormField(props: {
  id: Field | 'cv'
  label: string
  error?: string
  hint?: string
  /** Announce the error as soon as it appears (for a check that runs while focus stays put). */
  alert?: boolean
  children: (describedBy: string | undefined) => ReactNode
}) {
  const ids = [props.hint ? `${props.id}-hint` : null, props.error ? `${props.id}-error` : null]
  const describedBy = ids.filter(Boolean).join(' ') || undefined
  return (
    <div className="space-y-2">
      <label htmlFor={props.id} className="block text-sm font-medium">
        {props.label}
      </label>
      {props.hint ? (
        <p id={`${props.id}-hint`} className="text-sm text-ink-muted">
          {props.hint}
        </p>
      ) : null}
      {props.children(describedBy)}
      {props.error ? (
        <p id={`${props.id}-error`} role={props.alert ? 'alert' : undefined} className="flex items-center gap-1.5 text-sm font-medium text-ink">
          <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
          {props.error}
        </p>
      ) : null}
    </div>
  )
}

/** Step 3: the application form. Kept in memory and sent only when the round starts. */
export function CandidateFormPage() {
  const reqId = useParams().reqId ?? ''
  const navigate = useNavigate()
  const { draftFor, saveDraft, startedFor } = useApplication()
  const startedSession = startedFor(reqId)
  const { detail, error: loadError, retry } = useJob(reqId)
  const [values, setValues] = useState<FormValues>(() => ({ ...EMPTY_FORM, ...draftFor(reqId)?.candidate }))
  // A file input cannot be given a file back, so a CV kept from earlier is shown as text.
  const [cv, setCv] = useState<File | null>(() => draftFor(reqId)?.cv ?? null)
  const [errors, setErrors] = useState<FormErrors & { cv?: string }>({})
  const [submitCount, setSubmitCount] = useState(0)
  const formRef = useRef<HTMLFormElement>(null)

  // Move focus to the first wrong field only after the errors have rendered, so a screen
  // reader announces the field together with its message (aria-invalid, aria-describedby).
  useEffect(() => {
    if (submitCount === 0) return
    const first = FIELD_ORDER.find((f) => errors[f])
    if (first) formRef.current?.querySelector<HTMLElement>(`#${first}`)?.focus()
    // Only after a submit; typing that clears an error must not move the focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [submitCount])

  function set(field: Field, value: string) {
    setValues((prev) => ({ ...prev, [field]: value }))
    setErrors((prev) => (prev[field] ? { ...prev, [field]: undefined } : prev))
  }

  function chooseCv(file: File | null) {
    setCv(file)
    // Say at once if the new file will not do; clear the message when it will.
    setErrors((prev) => ({ ...prev, cv: file ? validateCv(file) : prev.cv }))
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (!detail) return
    const candidate = toCandidate(values)
    const cvError = validateCv(cv)
    if (candidate === null || cvError || cv === null) {
      setErrors({ ...validate(values), cv: cvError })
      setSubmitCount((n) => n + 1)
      return
    }
    saveDraft(reqId, { candidate, cv })
    navigate(`/prepare/${encodeURIComponent(reqId)}`)
  }

  const input = (field: Field, extra: Partial<ComponentProps<'input'>> = {}) => (
    describedBy: string | undefined,
  ) => (
    <Input
      id={field}
      value={values[field]}
      onChange={(e) => set(field, e.target.value)}
      aria-invalid={errors[field] ? true : undefined}
      aria-describedby={describedBy}
      className={CONTROL}
      {...extra}
    />
  )

  if (startedSession) {
    // Already applied in this tab (e.g. Back from the interview): no second application.
    return (
      <CandidateLayout>
        <div className="space-y-6">
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            You have already started this round
          </h1>
          <p className="max-w-[60ch] text-ink-muted">Your application was sent. Pick up where you left off.</p>
          <div className="flex flex-wrap items-center gap-4">
            <Button asChild className="h-11 rounded-sm px-5 text-base">
              <Link to={`/interview/${startedSession}`}>Continue your interview</Link>
            </Button>
            <Link to="/" className="text-sm font-medium text-ink underline underline-offset-4">
              Back to open positions
            </Link>
          </div>
        </div>
      </CandidateLayout>
    )
  }

  return (
    <CandidateLayout>
      <form ref={formRef} onSubmit={onSubmit} noValidate className="space-y-10">
        <Stepper current={2} />
        <div className="space-y-3">
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            {detail ? `Apply for ${detail.job.title}` : 'Your details'}
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            This is a prototype: use made-up details only. The panel sees them; the AI that reviews
            your answers never does.
          </p>
        </div>

        {loadError ? <PositionLoadError message={loadError} retry={retry} /> : null}

        <div className="grid gap-6 sm:grid-cols-2">
          <FormField id="first_name" label="First name" error={errors.first_name}>
            {input('first_name', { autoComplete: 'given-name' })}
          </FormField>
          <FormField id="last_name" label="Last name" error={errors.last_name}>
            {input('last_name', { autoComplete: 'family-name' })}
          </FormField>
          <FormField id="email" label="Email" error={errors.email}>
            {input('email', { type: 'email', autoComplete: 'email', inputMode: 'email' })}
          </FormField>
          <FormField id="phone" label="Contact number" error={errors.phone}>
            {input('phone', { type: 'tel', autoComplete: 'tel', inputMode: 'tel' })}
          </FormField>
          <FormField id="experience" label="Current experience" error={errors.experience}>
            {(describedBy) => (
              <select
                id="experience"
                value={values.experience}
                onChange={(e) => set('experience', e.target.value)}
                aria-invalid={errors.experience ? true : undefined}
                aria-describedby={describedBy}
                className="h-10 w-full rounded-sm border border-input-border bg-surface px-2.5 text-base md:text-sm"
              >
                <option value="">Choose…</option>
                {EXPERIENCE_OPTIONS.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            )}
          </FormField>
        </div>

        <FormField
          id="message"
          label="Message to the panel"
          hint="A few lines on why this role interests you."
          error={errors.message}
        >
          {(describedBy) => (
            <Textarea
              id="message"
              rows={4}
              maxLength={MAX_MESSAGE}
              value={values.message}
              onChange={(e) => set('message', e.target.value)}
              aria-invalid={errors.message ? true : undefined}
              aria-describedby={describedBy}
              className="rounded-sm border-input-border bg-surface aria-invalid:border-ink aria-invalid:ring-0"
            />
          )}
        </FormField>

        <FormField
          id="cv"
          label="Upload your CV"
          hint="PDF or Word (.docx), up to 2 MB. Use a made-up CV only. Reviewers can search masked excerpts locally and download the original file."
          error={errors.cv}
          alert
        >
          {(describedBy) => (
            <div className="space-y-2">
              <Input
                id="cv"
                type="file"
                accept={CV_ACCEPT}
                onChange={(e) => chooseCv(e.target.files?.[0] ?? null)}
                aria-invalid={errors.cv ? true : undefined}
                aria-describedby={[describedBy, cv ? 'cv-chosen' : null].filter(Boolean).join(' ') || undefined}
                className={`${CONTROL} cursor-pointer py-1.5 file:mr-3 file:h-7 file:cursor-pointer file:rounded-sm file:border file:border-input-border file:px-3`}
              />
              {/* Always mounted, so screen readers announce the text when a file is chosen. */}
              <p id="cv-chosen" className="text-sm text-ink-muted" aria-live="polite">
                {cv ? (
                  <>
                    Chosen: <span className="break-all text-ink">{cv.name}</span> ({formatSize(cv.size)})
                  </>
                ) : null}
              </p>
            </div>
          )}
        </FormField>

        <div className="flex justify-between gap-4">
          <Button asChild variant="outline" className="h-11 rounded-sm border-input-border px-5 text-base">
            <Link to={`/positions/${encodeURIComponent(reqId)}`}>Previous</Link>
          </Button>
          <Button type="submit" disabled={!detail} className="h-11 rounded-sm px-5 text-base">
            Next
          </Button>
        </div>
      </form>
    </CandidateLayout>
  )
}
