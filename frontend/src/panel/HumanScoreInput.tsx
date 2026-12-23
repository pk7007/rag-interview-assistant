import { useEffect, useRef, useState } from 'react'
import { ApiError, saveHumanScore } from '@/api/client'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { usePanel } from '@/panel/PanelAuth'

interface HumanScoreInputProps {
  sessionId: string
  rubricId: string
  initial: number | undefined
  onSaved: (rubricId: string, score: number | null) => void
}

type SaveState = { kind: 'idle' } | { kind: 'saving' } | { kind: 'saved' } | { kind: 'error'; message: string }

/** The panel member's own 0-5 score for one rubric item. Saves when the field loses focus. */
export function HumanScoreInput({ sessionId, rubricId, initial, onSaved }: HumanScoreInputProps) {
  const { token, handleAuthError, trackSave } = usePanel()
  // The row can disappear (sign-out, leaving the page) while a save is still running.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const [value, setValue] = useState(initial === undefined ? '' : String(initial))
  const [state, setState] = useState<SaveState>({ kind: 'idle' })
  // Refs, not state: Enter followed by blur fires two saves before React re-renders.
  const saved = useRef(initial === undefined ? '' : String(initial))
  const revision = useRef(0)
  const badInput = useRef(false) // the browser could not read the typed text as a number
  // Saves run one after another, so the server always ends with the last value typed.
  const queue = useRef<Promise<void>>(Promise.resolve())
  const inputId = `human-${rubricId}`
  const statusId = `${inputId}-status`

  function save() {
    // A garbled entry such as "3e" reads as '' in the browser; never treat that as "clear".
    if (badInput.current) {
      setState({ kind: 'error', message: 'Use a whole number from 0 to 5.' })
      return
    }
    const score = value === '' ? null : Number(value)
    if (score !== null && !(Number.isInteger(score) && score >= 0 && score <= 5)) {
      setState({ kind: 'error', message: 'Use a whole number from 0 to 5.' })
      return
    }
    const submitted = revision.current
    queue.current = queue.current.then(async () => {
      if (value === saved.current) return
      if (revision.current === submitted && mounted.current) setState({ kind: 'saving' })
      try {
        await saveHumanScore(sessionId, rubricId, score, token)
        saved.current = value
        if (!mounted.current) return
        if (revision.current === submitted) setState({ kind: 'saved' })
        onSaved(rubricId, score)
      } catch (err) {
        if (handleAuthError(err, token) || !mounted.current || revision.current !== submitted) return
        setState({
          kind: 'error',
          message: err instanceof ApiError ? err.message : 'Not saved. Try again.',
        })
      }
    })
    trackSave(queue.current)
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
        onChange={(e) => {
          revision.current += 1
          badInput.current = e.target.validity.badInput
          setValue(e.target.value)
          setState({ kind: 'idle' }) // an old "Saved" or error no longer describes this value
        }}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') save()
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
