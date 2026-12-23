import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { useParams } from 'react-router'
import { ApiError, getNextQuestion, getSession, submitAnswer } from '@/api/client'
import type { QuestionOut, SessionOut } from '@/api/types'
import { useApplication } from '@/candidate/application'
import { ErrorNotice } from '@/components/ErrorNotice'
import { CandidateLayout, Eyebrow } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'

export const MAX_ANSWER_CHARS = 5000 // same limit as the API (app/api_candidate.py)
const SAVING_NOTICE = 'Saving your answer…'
const NEAR_LIMIT = 4500

// 'no-access': this tab has no token for the interview (e.g. after a reload, which clears memory).
type Phase = 'loading' | 'question' | 'done' | 'failed' | 'no-access'

const ROLE_NAMES = { backend: 'Backend', data: 'Data', ml: 'ML' } as const

/** Interview: one question at a time. Never shows a score, a rubric or a hint. */
export function InterviewPage() {
  const { sessionId = '' } = useParams()
  // The candidate token is kept in memory only; the routes key this page by session id.
  const token = useApplication().tokenFor(sessionId) ?? ''
  const [phase, setPhase] = useState<Phase>(token ? 'loading' : 'no-access')
  const [session, setSession] = useState<SessionOut | null>(null)
  const [question, setQuestion] = useState<QuestionOut | null>(null)
  const [answer, setAnswer] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // The answer was saved but the next question did not load: offer a retry, not a resubmit.
  const [nextFailed, setNextFailed] = useState(false)
  // A ref, not just state: two clicks in the same frame both see submitting === false in state,
  // but the ref is set synchronously, so only one request is ever sent.
  const inFlight = useRef(false)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [loadAttempt, setLoadAttempt] = useState(0) // bumped by "Try again" after a failed load

  const loadNext = useCallback(async () => {
    const next = await getNextQuestion(sessionId, token)
    if (next.done || next.question === null) {
      setPhase('done')
      return
    }
    setQuestion(next.question)
    setPhase('question')
  }, [sessionId, token])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    Promise.all([getSession(sessionId, token), getNextQuestion(sessionId, token)])
      .then(([s, next]) => {
        if (cancelled) return
        setSession(s)
        if (next.done || next.question === null) setPhase('done')
        else {
          setQuestion(next.question)
          setPhase('question')
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setError(err instanceof ApiError ? err.message : 'The interview could not be loaded.')
        setPhase('failed')
      })
    return () => {
      cancelled = true
    }
  }, [sessionId, token, loadAttempt])

  function reload() {
    setError(null)
    setPhase('loading')
    setLoadAttempt((n) => n + 1)
  }

  // Move focus to each new question (and to the closing message) so keyboard and
  // screen-reader users start there.
  useEffect(() => {
    if (phase === 'question' || phase === 'done') headingRef.current?.focus()
  }, [phase, question?.qid])

  // Keep raw drafts out of storage. Ask the browser to warn before a reload or tab close.
  const unsaved = phase === 'question' && answer.trim() !== ''
  useEffect(() => {
    if (!unsaved) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  async function retryNext() {
    if (inFlight.current) return
    inFlight.current = true
    setSubmitting(true)
    setNotice('Loading the next question…')
    setError(null)
    try {
      await loadNext()
      setNextFailed(false)
    } catch {
      setError('The next question could not be loaded. Try again.')
    } finally {
      setNotice(null)
      inFlight.current = false
      setSubmitting(false)
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (inFlight.current || question === null || answer.trim() === '') return
    inFlight.current = true
    setSubmitting(true)
    setError(null)
    setNotice(SAVING_NOTICE) // announced, so nobody waits in silence
    let saved = false
    try {
      const result = await submitAnswer(sessionId, token, question.qid, answer)
      saved = true
      setAnswer('')
      setNotice(null)
      if (result.session_complete) setPhase('done')
      else {
        setNotice('Your answer was saved.')
        await loadNext()
      }
    } catch (err) {
      setNotice(null)
      if (saved) {
        setNextFailed(true)
        setError('Your answer was saved, but the next question could not be loaded. Try again.')
        return
      }
      if (err instanceof ApiError && err.code === 'interview_complete') setPhase('done')
      else if (err instanceof ApiError && err.code === 'answer_mismatch') {
        // Already answered (e.g. in another tab): move on to the current question.
        setAnswer('')
        setNotice('That question was already answered.')
        await loadNext().catch(() => {
          // Offer the retry button; resubmitting would only get the same 409 again.
          setNextFailed(true)
          setError('The next question could not be loaded. Try again.')
        })
      } else {
        setError(err instanceof ApiError ? err.message : 'Your answer could not be sent.')
      }
    } finally {
      inFlight.current = false
      setSubmitting(false)
    }
  }

  if (phase === 'loading') {
    return (
      <CandidateLayout>
        <div className="space-y-4" aria-busy="true" aria-label="Loading the question">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      </CandidateLayout>
    )
  }

  if (phase === 'no-access') {
    return (
      <CandidateLayout>
        <div className="space-y-4">
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            This interview cannot be opened here
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            For your privacy, an interview continues only in the browser tab where you applied.
            Answers you already sent are saved. If the tab was closed or reloaded, contact the
            recruiter for this position.
          </p>
        </div>
      </CandidateLayout>
    )
  }

  if (phase === 'failed') {
    return (
      <CandidateLayout>
        <div className="space-y-4">
          <ErrorNotice message={error ?? 'The interview could not be loaded.'} />
          <Button type="button" onClick={reload} className="h-11 rounded-sm px-5 text-base">
            Try again
          </Button>
        </div>
      </CandidateLayout>
    )
  }

  if (phase === 'done') {
    return (
      <CandidateLayout>
        <div className="space-y-4">
          <Eyebrow>Round complete</Eyebrow>
          <h1
            ref={headingRef}
            tabIndex={-1}
            className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em] outline-none"
          >
            Thank you. Your answers are saved.
          </h1>
          <p className="max-w-[60ch] text-ink-muted">
            The panel will review them and contact you about the next step. You can close this
            window now.
          </p>
        </div>
      </CandidateLayout>
    )
  }

  const count = answer.length
  return (
    <CandidateLayout>
      <form onSubmit={onSubmit} className="space-y-10">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            {session ? (
              <span className="rounded-sm border border-hairline px-2 py-0.5 font-mono text-xs tracking-[0.08em] text-ink uppercase">
                {ROLE_NAMES[session.role]}
              </span>
            ) : null}
            <Eyebrow as="span">
              Question {question?.position} of {question?.total}
            </Eyebrow>
          </div>
          <h1
            ref={headingRef}
            tabIndex={-1}
            className="max-w-[65ch] text-[1.375rem] leading-[1.45] font-medium text-balance outline-none"
          >
            {question?.question}
          </h1>
        </div>

        <div className="space-y-3">
          <Label htmlFor="answer" className="text-base font-medium">
            Your answer
          </Label>
          <p id="answer-hint" className="text-sm text-ink-muted">
            Explain in your own words. Short examples help. Do not include personal details.
          </p>
          <Textarea
            id="answer"
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            maxLength={MAX_ANSWER_CHARS}
            rows={10}
            aria-describedby="answer-hint answer-count"
            readOnly={submitting || nextFailed}
            className="min-h-60 rounded-sm border-input-border bg-surface text-base leading-relaxed"
          />
          <p
            id="answer-count"
            className={count >= NEAR_LIMIT ? 'text-right font-mono text-xs font-semibold text-ink' : 'text-right font-mono text-xs text-ink-muted'}
          >
            {count.toLocaleString('en-IN')} / {MAX_ANSWER_CHARS.toLocaleString('en-IN')} characters
          </p>
        </div>

        <div aria-live="polite" className="min-h-6 text-sm text-ink-muted">
          {notice}
        </div>
        {error ? <ErrorNotice message={error} /> : null}

        {nextFailed ? (
          <Button
            type="button"
            aria-disabled={submitting || undefined}
            onClick={() => void retryNext()}
            className="h-11 rounded-sm px-5 text-base aria-disabled:opacity-50"
          >
            Load the next question
          </Button>
        ) : (
          <Button
            type="submit"
            // While sending, aria-disabled (not disabled) keeps keyboard focus on the button;
            // the inFlight ref still blocks a second submit.
            disabled={!submitting && answer.trim() === ''}
            aria-disabled={submitting || undefined}
            className="h-11 rounded-sm px-5 text-base aria-disabled:opacity-50"
          >
            {submitting ? 'Submitting…' : 'Submit answer'}
          </Button>
        )}
      </form>
    </CandidateLayout>
  )
}
