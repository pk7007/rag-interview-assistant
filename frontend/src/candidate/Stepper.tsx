import { Check } from 'lucide-react'
import { cn } from '@/lib/utils'

const STEPS =['Open positions', 'Position details', 'Your details', 'Prepare'] as const

/**
 * Where the candidate is in the application. Candidate mode uses no semantic colour
 * (DESIGN.md), so done, current and upcoming differ by ink weight, a tick and text.
 */
export function Stepper({ current }: { current: number }) {
  return (
    <nav aria-label="Application steps">
      <ol className="grid grid-cols-2 gap-x-2 gap-y-4 sm:grid-cols-4">
        {STEPS.map((label, index) => {
          const done = index < current
          const active = index === current
          return (
            <li
              key={label}
              aria-current={active ? 'step' : undefined}
              className={cn(
                'flex flex-col gap-2 border-t-2 pt-3 text-sm',
                done || active ? 'border-ink text-ink' : 'border-hairline text-ink-muted',
                active && 'font-semibold',
              )}
            >
              <span className="flex items-center gap-1.5 font-mono text-xs tracking-[0.08em] uppercase">
                {done ? <Check aria-hidden="true" className="size-3.5" /> : null}
                Step {index + 1}
                {done ? <span className="sr-only">, done</span> : null}
                {active ? <span className="sr-only">, current step</span> : null}
              </span>
              <span className="leading-snug">{label}</span>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
