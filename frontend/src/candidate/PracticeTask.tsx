import type { Role } from '@/api/types'
import { Textarea } from '@/components/ui/textarea'

// Fictional exercises live outside the interview bank and never enter the scoring flow.
const examples = {
  backend: {
    prompt: 'Your team needs a handoff before a service demo. The presenter is away until noon. What would you tell the organizer?',
    answer: 'The presenter returns at noon. Could we move the demo to 1 pm? If the time is fixed, I can walk through the slides instead.',
    check: 'Did you describe the constraint and offer a workable alternative?',
  },
  data: {
    prompt: 'A teammate asks for the latest report before a meeting. Two reports have similar titles. What would you ask?',
    answer: 'Do you need the weekly sales report or the monthly forecast? Please send the meeting time so I can confirm when to share it.',
    check: 'Did you clarify the report and its deadline?',
  },
  ml: {
    prompt: 'A project lead wants a model demo for a visiting group. You know nothing about the audience. What would you ask first?',
    answer: 'Who is attending and what do they want to learn? I can prepare a short walkthrough for visitors or a longer discussion for the project team.',
    check: 'Did you ask about the audience and explain how you would adapt the demo?',
  },
} satisfies Record<Role, { prompt: string; answer: string; check: string }>

export function PracticeTask({ role }: { role: Role }) {
  const example = examples[role]
  return (
    <details className="rounded-md border border-hairline bg-surface px-5">
      <summary className="cursor-pointer py-4 font-medium text-ink">
        Try a practice question (optional, unscored)
      </summary>
      <div className="max-w-[65ch] space-y-4 pb-5">
        <p id="practice-note" className="text-sm text-ink-muted">
          This fictional example is separate from the interview. Your draft stays on this page
          and disappears when you leave.
        </p>
        <label htmlFor="practice-draft" className="block leading-relaxed">{example.prompt}</label>
        {/* An unnamed, uncontrolled field keeps the draft out of the application and session. */}
        <Textarea
          id="practice-draft"
          aria-describedby="practice-note"
          autoComplete="off"
          spellCheck={false}
          className="min-h-28 rounded-sm border-input-border md:text-base"
        />
        <details className="space-y-3">
          <summary className="cursor-pointer py-2 font-medium text-ink">Sample answer and self-check</summary>
          <p className="leading-relaxed">{example.answer}</p>
          <p className="font-medium">{example.check}</p>
        </details>
      </div>
    </details>
  )
}
