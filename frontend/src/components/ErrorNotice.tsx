import { CircleAlert } from 'lucide-react'
import { cn } from '@/lib/utils'

interface ErrorNoticeProps {
  message: string
  /** Panel mode may use crimson for system errors; candidate mode stays ink (DESIGN.md). */
  tone?: 'candidate' | 'panel'
}

/** An error as text plus an icon (never colour alone), announced to screen readers. */
export function ErrorNotice({ message, tone = 'candidate' }: ErrorNoticeProps) {
  return (
    <div
      role="alert"
      className={cn(
        'flex items-start gap-3 rounded-md border px-4 py-3 text-sm',
        tone === 'panel'
          ? 'border-error/30 bg-error-tint text-error'
          : 'border-input-border bg-surface text-ink',
      )}
    >
      <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <p>{message}</p>
    </div>
  )
}
