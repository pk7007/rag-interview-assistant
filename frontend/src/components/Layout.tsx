import type { ReactNode } from 'react'
import { Link } from 'react-router'

function Wordmark({ suffix }: { suffix?: string }) {
  return (
    <Link
      to="/"
      className="font-mono text-xs font-medium tracking-[0.12em] text-ink uppercase no-underline"
    >
      Interview Beacon{suffix ? <span className="text-ink-muted"> / {suffix}</span> : null}
    </Link>
  )
}

/** Candidate mode: one calm 720px column, nothing evaluative (DESIGN.md). */
export function CandidateLayout({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-[720px] flex-col px-6">
      <header className="flex items-center justify-between border-b border-hairline py-5">
        <Wordmark />
        <span className="text-sm text-ink-muted">Technical round</span>
      </header>
      <main id="main" tabIndex={-1} className="flex-1 py-16 focus:outline-none">
        {children}
      </main>
    </div>
  )
}

/** Panel mode: wider 1120px canvas for auditing evidence. */
export function PanelLayout({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-[1120px] flex-col px-6">
      <header className="flex items-center justify-between gap-4 border-b border-hairline py-5">
        <Wordmark suffix="Panel" />
        {actions}
      </header>
      <main id="main" tabIndex={-1} className="flex-1 py-10 focus:outline-none">
        {children}
      </main>
    </div>
  )
}

/** Small uppercase mono label, e.g. "QUESTION 2 OF 5". */
export function Eyebrow({ children, as: Tag = 'p' }: { children: ReactNode; as?: 'p' | 'span' }) {
  return (
    <Tag className="font-mono text-xs font-medium tracking-[0.08em] text-ink-muted uppercase">
      {children}
    </Tag>
  )
}
