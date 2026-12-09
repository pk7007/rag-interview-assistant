import { useState } from 'react'
import { ApiError, saveHumanScore } from '@/api/client'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

interface HumanScoreInputProps {
  sessionId: string
  rubricId: string
  initial: number | undefined
  token: string
  onSaved: (rubricId: string, score: number | null) => void
}

type SaveState = { kind: 'idle' } | { kind: 'saving' } | { kind: 'saved' } | { kind: 'error'; message: string }

/** The panel member's own 0-5 score for one rubric item. Saves when the field loses focus. */
export function HumanScoreInput({ sessionId, rubricId, initial, token, onSaved }: HumanScoreInputProps) {
  const [value, setValue] = useState(initial === undefined ? '' : String(initial))
  const [saved, setSaved] = useState(initial === undefined ? '' : String(initial))
  const [state, setState] = useState<SaveState>({ kind: 'idle' })
  const inputId = `human-${rubricId}`
  const statusId = `${inputId}-status`

  async function save() {
    if (value === saved) return
    const score = value === '' ? null : Number(value)
    if (score !== null && !(Number.isInteger(score) && score >= 0 && score <= 5)) {
      setState({ kind: 'error', message: 'Use a whole number from 0 to 5.' })
      return
    }
    setState({ kind: 'saving' })
    try {
      await saveHumanScore(sessionId, rubricId, score, token)
      setSaved(value)
      setState({ kind: 'saved' })
      onSaved(rubricId, score)
    } catch (err) {
      setState({
        kind: 'error',
        message: err instanceof ApiError ? err.message : 'Not saved. Try again.',
      })
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Label htmlFor={inputId} className="text-sm font-medium">
        Your score
      </Label>
      <Input
        id={inputId}
        type="number"
        inputMode="numeric"
        min={0}
        max={5}
        step={1}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onBlur={() => void save()}
        onKeyDown={(e) => {
          if (e.key === 'Enter') void save()
        }}
        aria-describedby={statusId}
        aria-invalid={state.kind === 'error' || undefined}
        className="h-9 w-20 rounded-sm border-input-border bg-surface font-mono"
      />
      <span className="font-mono text-xs text-ink-muted">/ 5</span>
      <span id={statusId} role="status" className="text-xs text-ink-muted">
        {state.kind === 'saving' ? 'Saving…' : null}
        {state.kind === 'saved' ? 'Saved' : null}
        {state.kind === 'error' ? <span className="text-error">{state.message}</span> : null}
      </span>
    </div>
  )
}
