import { Link, useParams } from 'react-router'
import { Stepper } from '@/candidate/Stepper'
import { useJob } from '@/candidate/useJob'
import { PositionLoadError } from '@/candidate/PositionLoadError'
import { CandidateLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatDate } from '@/lib/dates'

/** Step 2: the job description of one position. */
export function PositionDetailsPage() {
  const reqId = useParams().reqId ?? ''
  const { detail, error, retry } = useJob(reqId)
  const job = detail?.job

  return (
    <CandidateLayout>
      <div className="space-y-10">
        <Stepper current={1} />
        {error ? <PositionLoadError message={error} retry={retry} /> : null}
        {!job && !error ? <Skeleton className="h-80 w-full" /> : null}

        {job ? (
          <article className="space-y-8">
            <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
              {job.title}
            </h1>

            <dl className="grid grid-cols-2 gap-x-8 gap-y-4 border-y border-hairline py-5 text-sm sm:grid-cols-5">
              {[
                ['Reference', job.req_id],
                ['Experience', job.experience],
                ['Location', job.location],
                ['Posted', formatDate(job.posted_at)],
                ['Apply before', formatDate(job.apply_before)],
              ].map(([term, value]) => (
                <div key={term} className="space-y-1">
                  <dt className="font-mono text-xs tracking-[0.08em] text-ink-muted uppercase">{term}</dt>
                  <dd className="font-medium text-ink">{value}</dd>
                </div>
              ))}
            </dl>

            <section aria-labelledby="jd-heading" className="space-y-4">
              <h2 id="jd-heading" className="text-xl font-semibold">
                Job description
              </h2>
              <ul className="max-w-[65ch] list-disc space-y-2 pl-5 leading-relaxed">
                {job.description.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </section>
          </article>
        ) : null}

        <div className="flex justify-between gap-4">
          <Button asChild variant="outline" className="h-11 rounded-sm border-input-border px-5 text-base">
            <Link to="/">Previous</Link>
          </Button>
          {job ? (
            <Button asChild className="h-11 rounded-sm px-5 text-base">
              <Link to={`/apply/${encodeURIComponent(job.req_id)}`}>Apply for this position</Link>
            </Button>
          ) : null}
        </div>
      </div>
    </CandidateLayout>
  )
}
