import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { ApiError, startSession } from '@/api/client'
import type { Role } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { CandidateLayout, Eyebrow } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Slider } from '@/components/ui/slider'

const ROLES: Array<{ value: Role; title: string; detail: string }> = [
  { value: 'backend', title: 'Backend engineer', detail: 'APIs, databases, concurrency, caching' },
  { value: 'data', title: 'Data engineer', detail: 'SQL, pipelines, data modelling' },
  { value: 'ml', title: 'ML engineer', detail: 'Model training, evaluation, deployment' },
]
function isRole(value: string): value is Role {
  return ROLES.some((r) => r.value === value)
}

const MIN_QUESTIONS = 1
const MAX_QUESTIONS = 10

/** Setup: choose the role and the number of questions, then start (POST /sessions). */
export function SetupPage() {
  const navigate = useNavigate()
  const [role, setRole] = useState<Role>('backend')
  const [count, setCount] = useState(5)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (starting) return
    setStarting(true)
    setError(null)
    try {
      const session = await startSession(role, count)
      navigate(`/interview/${session.session_id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Please try again.')
      setStarting(false)
    }
  }

  return (
    <CandidateLayout>
      <form onSubmit={onSubmit} className="space-y-12">
        <div className="space-y-3">
          <Eyebrow>First technical round</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Start the technical round
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            You will answer one question at a time in your own words. There is no timer on this
            screen, and your answers are reviewed by people on the panel.
          </p>
        </div>

        <fieldset className="space-y-4">
          <legend id="role-label" className="mb-4 text-base font-medium">Role</legend>
          <RadioGroup
            aria-labelledby="role-label"
            value={role}
            onValueChange={(value) => {
              if (isRole(value)) setRole(value)
            }}
            className="gap-3"
          >
            {ROLES.map((r) => (
              <Label
                key={r.value}
                htmlFor={`role-${r.value}`}
                className="flex cursor-pointer items-start gap-4 rounded-md border border-hairline bg-surface px-5 py-4 font-normal transition-colors has-[[data-state=checked]]:border-ink"
              >
                <RadioGroupItem id={`role-${r.value}`} value={r.value} className="mt-1" />
                <span className="space-y-1">
                  <span className="block font-medium text-ink">{r.title}</span>
                  <span className="block text-sm text-ink-muted">{r.detail}</span>
                </span>
              </Label>
            ))}
          </RadioGroup>
        </fieldset>

        <div className="space-y-4">
          <div className="flex items-baseline justify-between">
            <Label id="count-label" className="text-base font-medium">
              Number of questions
            </Label>
            <output aria-live="polite" className="font-mono text-sm text-ink">
              {count} {count === 1 ? 'question' : 'questions'}
            </output>
          </div>
          <Slider
            aria-labelledby="count-label"
            thumbLabel="Number of questions"
            min={MIN_QUESTIONS}
            max={MAX_QUESTIONS}
            step={1}
            value={[count]}
            onValueChange={([value]) => setCount(value ?? count)}
          />
          <div className="flex justify-between font-mono text-xs text-ink-muted" aria-hidden="true">
            <span>{MIN_QUESTIONS}</span>
            <span>{MAX_QUESTIONS}</span>
          </div>
        </div>

        {error ? <ErrorNotice message={error} /> : null}

        <Button type="submit" disabled={starting} className="h-11 rounded-sm px-5 text-base">
          {starting ? 'Starting…' : 'Start technical round'}
        </Button>
      </form>
    </CandidateLayout>
  )
}
