import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { ApiError, listJobs } from '@/api/client'
import type { Job } from '@/api/types'
import { Stepper } from '@/candidate/Stepper'
import { PositionLoadError } from '@/candidate/PositionLoadError'
import { CandidateLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { formatDate } from '@/lib/dates'

function matches(job: Job, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  return [job.req_id, job.title, job.location, job.experience].some((f) => f.toLowerCase().includes(q))
}

/** Step 1: the open positions, with search; pick one and go on to its details. */
export function PositionsPage() {
  const navigate = useNavigate()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    listJobs()
      .then((rows) => {
        if (!cancelled) setJobs(rows)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Positions could not be loaded.')
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  function retry() {
    setError(null)
    setAttempt(n => n + 1)
  }

  const visible = jobs?.filter((job) => matches(job, query)) ?? []
  // A position hidden by the search is not a choice any more: Next must not open it.
  const chosen = visible.some((job) => job.req_id === selected) ? selected : null

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (chosen) navigate(`/positions/${encodeURIComponent(chosen)}`)
  }

  return (
    <CandidateLayout>
      <form onSubmit={onSubmit} className="space-y-10">
        <Stepper current={0} />
        <div className="space-y-3">
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Open positions
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            Choose a position to read its description. You can apply and take the first technical
            round straight after.
          </p>
        </div>

        {error ? <PositionLoadError message={error} retry={retry} /> : null}
        {jobs === null && error === null ? <Skeleton className="h-56 w-full" /> : null}

        {jobs !== null ? (
          <fieldset className="space-y-4">
            <legend className="sr-only">Choose a position</legend>
            <div className="flex flex-wrap items-end justify-between gap-4">
              <p aria-live="polite" className="text-sm text-ink-muted">
                {visible.length} of {jobs.length} positions
              </p>
              <div className="w-full space-y-2 sm:w-64">
                <label htmlFor="position-search" className="text-sm font-medium">
                  Search positions
                </label>
                <Input
                  id="position-search"
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="h-10 rounded-sm border-input-border bg-surface"
                />
              </div>
            </div>

            <div className="overflow-x-auto rounded-md border border-hairline bg-surface">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-hairline">
                  <tr className="font-mono text-xs tracking-[0.08em] text-ink-muted uppercase">
                    <th scope="col" className="w-10 px-4 py-3 font-medium">
                      <span className="sr-only">Select</span>
                    </th>
                    <th scope="col" className="px-2 py-3 font-medium">Position</th>
                    <th scope="col" className="px-4 py-3 font-medium">Experience</th>
                    <th scope="col" className="px-4 py-3 font-medium">Location</th>
                    <th scope="col" className="px-4 py-3 font-medium">Posted</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((job) => {
                    const id = `job-${job.req_id}`
                    return (
                      <tr
                        key={job.req_id}
                        className="border-b border-hairline last:border-0 has-[:checked]:bg-canvas"
                      >
                        <td className="px-4 py-3">
                          <input
                            id={id}
                            type="radio"
                            name="position"
                            value={job.req_id}
                            checked={chosen === job.req_id}
                            onChange={() => setSelected(job.req_id)}
                            aria-describedby={`${id}-exp ${id}-loc`}
                            className="size-4 accent-ink"
                          />
                        </td>
                        <td className="px-2 py-3">
                          <label htmlFor={id} className="block cursor-pointer">
                            <span className="block font-medium text-ink">{job.title}</span>
                            <span className="font-mono text-xs text-ink-muted">{job.req_id}</span>
                          </label>
                        </td>
                        <td id={`${id}-exp`} className="px-4 py-3 whitespace-nowrap">{job.experience}</td>
                        <td id={`${id}-loc`} className="px-4 py-3">{job.location}</td>
                        <td className="px-4 py-3 whitespace-nowrap">{formatDate(job.posted_at)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              {visible.length === 0 ? (
                <p className="px-4 py-6 text-sm text-ink-muted">No positions match that search.</p>
              ) : null}
            </div>
          </fieldset>
        ) : null}

        <div className="flex justify-end">
          <Button type="submit" disabled={!chosen} className="h-11 rounded-sm px-5 text-base">
            Next
          </Button>
        </div>
      </form>
    </CandidateLayout>
  )
}
