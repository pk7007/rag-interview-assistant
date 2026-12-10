import type { CandidateSummary } from '@/api/types'

/** Panel only: the application form the candidate filled in. Rendered as plain text. */
export function CandidateDetails({ candidate }: { candidate: CandidateSummary }) {
  const rows: Array<[string, string]> = [
    ['Name', `${candidate.first_name} ${candidate.last_name}`],
    ['Applied for', `${candidate.job_title} (${candidate.req_id})`],
    ['Experience', candidate.experience],
    ['Email', candidate.email],
    ['Contact number', candidate.phone],
    ['Message', candidate.message],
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
