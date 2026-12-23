import { useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router'
import { ApiError, startSession } from '@/api/client'
import { useApplication } from '@/candidate/application'
import { PracticeTask } from '@/candidate/PracticeTask'
import { PositionLoadError } from '@/candidate/PositionLoadError'
import { Stepper } from '@/candidate/Stepper'
import { useJob } from '@/candidate/useJob'
import { ErrorNotice } from '@/components/ErrorNotice'
import { CandidateLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'

/** The message to show when the round could not start. A CV problem says where to fix it. */
function startError(err: unknown): string {
  if (!(err instanceof ApiError)) return 'Something went wrong. Please try again.'
  if (err.code === 'timeout') {
    return 'The server took too long to reply. Your application may already have been sent, so wait a minute before trying again.'
  }
  if (err.code === 'cv_type' || err.code === 'cv_too_large') {
    return 'Your CV could not be accepted: it must be a PDF or Word (.docx) file of 2 MB or less. Go back to Previous and choose another file.'
  }
  return err.message
}

/**
 * Step 4: what to revise and how the round works, then start it. The topics come from the
 * question bank for this role (no AI, nothing about the candidate).
 */
export function SuggestionsPage() {
  const reqId = useParams().reqId ?? ''
  const navigate = useNavigate()
  const { draftFor, clearDrafts, startedFor, markStarted } = useApplication()
  const { detail, error: loadError, retry } = useJob(reqId)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const inFlight = useRef(false) // blocks a double click before the re-render disables the button
  const [started, setStarted] = useState(false)
  const draft = draftFor(reqId)

  // Reached without the form (e.g. after a page reload, which clears it): fill it in first.
  // Not after starting: the form is cleared on purpose then, on the way to the interview.
  const startedSession = startedFor(reqId)
  if (!draft && !started && startedSession) {
    return <Navigate to={`/interview/${startedSession}`} replace />
  }
  if (!draft && !started) {
    return <Navigate to={`/apply/${encodeURIComponent(reqId)}`} replace />
  }

  async function start() {
    if (inFlight.current || !draft || !detail) return
    inFlight.current = true
    setStarting(true)
    setError(null)
    try {
      const session = await startSession(reqId, draft.candidate, draft.cv, draft.requestKey)
      setStarted(true) // same batch as clearDrafts below, so no redirect back to the form
      markStarted(reqId, session.session_id, session.candidate_token)
      // replace: Back from the interview must not return here and offer a second application.
      navigate(`/interview/${session.session_id}`, { replace: true })
      clearDrafts() // the server has the form and the CV now; do not keep them in the browser
    } catch (err) {
      setError(startError(err))
      inFlight.current = false
      setStarting(false)
    }
  }

  const job = detail?.job

  return (
    <CandidateLayout>
      <div className="space-y-10">
        <Stepper current={3} />
        <div className="space-y-3">
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Get ready for the technical round
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            {job
              ? `You will answer ${job.num_questions} questions for ${job.title}, one at a time, in your own words.`
              : 'You will answer a few questions, one at a time, in your own words.'}{' '}
            There is no timer, and people on the panel read every answer.
          </p>
        </div>

        {loadError ? <PositionLoadError message={loadError} retry={retry} /> : null}
        {!detail && !loadError ? <Skeleton className="h-48 w-full" /> : null}

        {detail ? (
          <section aria-labelledby="topics-heading" className="space-y-4">
            <h2 id="topics-heading" className="text-xl font-semibold">
              Topics to revise
            </h2>
            <div className="divide-y divide-hairline rounded-md border border-hairline bg-surface">
              {detail.prep_topics.map((t) => (
                <div key={t.topic} className="space-y-2 px-5 py-4">
                  <h3 className="font-medium text-ink">{t.topic}</h3>
                  <ul className="flex flex-wrap gap-2">
                    {t.concepts.map((c) => (
                      <li key={c} className="rounded-sm border border-hairline px-2 py-0.5 text-sm text-ink-muted">
                        {c}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </section>
        ) : null}

        <section aria-labelledby="tips-heading" className="space-y-3">
          <h2 id="tips-heading" className="text-xl font-semibold">
            How to answer well
          </h2>
          <ul className="max-w-[65ch] list-disc space-y-2 pl-5 leading-relaxed">
            <li>Explain the idea first, then give a short example from your own work or study.</li>
            <li>Say when you would not use an approach, and why.</li>
            <li>Keep personal details out of your answers; they are not needed.</li>
          </ul>
        </section>

        {job ? <PracticeTask key={job.req_id} role={job.role} /> : null}

        {error ? <ErrorNotice message={error} /> : null}

        <div className="flex justify-between gap-4">
          {starting ? (
            // Not a link while the round is starting: leaving now would still create a session.
            <Button disabled variant="outline" className="h-11 rounded-sm border-input-border px-5 text-base">
              Previous
            </Button>
          ) : (
            <Button asChild variant="outline" className="h-11 rounded-sm border-input-border px-5 text-base">
              <Link to={`/apply/${encodeURIComponent(reqId)}`}>Previous</Link>
            </Button>
          )}
          <Button
            type="button"
            onClick={start}
            disabled={starting || !detail}
            className="h-11 rounded-sm px-5 text-base"
          >
            {starting ? 'Starting…' : 'Start technical round'}
          </Button>
        </div>
      </div>
    </CandidateLayout>
  )
}
