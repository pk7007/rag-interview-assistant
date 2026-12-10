import { useRef, useState, type ReactNode } from 'react'
import { ApiError, downloadCv } from '@/api/client'
import type { CandidateSummary, CvSummary } from '@/api/types'
import { Button } from '@/components/ui/button'
import { formatSize } from '@/lib/size'
import { usePanel } from '@/panel/PanelAuth'

/** Hand a downloaded file to the browser as a normal "save" (no new tab, nothing runs). */
function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  // Revoke a moment later: some browsers read the URL after click() returns.
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** The CV's name and size, and a Download button. The token goes in a header, never a URL. */
function CvRow({ sessionId, cv }: { sessionId: string; cv: CvSummary }) {
  const { token, handleAuthError } = usePanel()
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false) // blocks a double click before the re-render disables the button
  const [error, setError] = useState<string | null>(null)

  async function download() {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(null)
    try {
      saveFile(await downloadCv(sessionId, token), cv.filename)
    } catch (err) {
      if (!handleAuthError(err, token)) {
        setError(err instanceof ApiError ? err.message : 'The CV could not be downloaded.')
      }
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="break-all">
          {cv.filename} <span className="text-ink-muted">({formatSize(cv.size)})</span>
        </span>
        <Button
          type="button"
          variant="outline"
          onClick={download}
          disabled={busy}
          aria-busy={busy}
          className="h-9 rounded-sm border-input-border"
        >
          {busy ? 'Downloading…' : 'Download CV'}
        </Button>
      </div>
      {error ? (
        <p role="alert" className="text-sm font-medium text-error">
          {error}
        </p>
      ) : null}
    </div>
  )
}

/** Panel only: the application form the candidate filled in. Rendered as plain text. */
export function CandidateDetails({ sessionId, candidate }: { sessionId: string; candidate: CandidateSummary }) {
  const rows: Array<[string, ReactNode]> = [
    ['Name', `${candidate.first_name} ${candidate.last_name}`],
    ['Applied for', `${candidate.job_title} (${candidate.req_id})`],
    ['Experience', candidate.experience],
    ['Email', candidate.email],
    ['Contact number', candidate.phone],
    ['Message', candidate.message],
    ['CV', candidate.cv ? <CvRow sessionId={sessionId} cv={candidate.cv} /> : 'Not uploaded'],
  ]
  return (
    <section aria-labelledby="candidate-heading" className="rounded-md border border-hairline bg-surface">
      <h2 id="candidate-heading" className="border-b border-hairline px-4 py-3 text-base font-semibold">
        Candidate
      </h2>
      <dl className="grid gap-x-8 gap-y-3 px-4 py-4 text-sm sm:grid-cols-[10rem_1fr]">
        {rows.map(([term, value]) => (
          <div key={term} className="contents">
            <dt className="font-mono text-xs tracking-[0.08em] text-ink-muted uppercase sm:pt-0.5">{term}</dt>
            <dd className="max-w-[70ch] whitespace-pre-line break-words text-ink">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
