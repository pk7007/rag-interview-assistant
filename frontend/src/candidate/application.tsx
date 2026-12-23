import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'
import type { CandidateIn } from '@/api/types'

// The application form and the chosen CV live in memory only, from "Your details" to "Start
// technical round". Nothing goes in localStorage or the URL, so personal details are not left
// in the browser.

/** One filled-in application: the form fields plus the CV file. */
export interface Draft {
  candidate: CandidateIn
  cv: File
  requestKey: string
}

interface ApplicationState {
  /** The application already filled in for this position, if any. */
  draftFor: (reqId: string) => Draft | undefined
  saveDraft: (reqId: string, draft: Omit<Draft, 'requestKey'>) => void
  clearDrafts: () => void
  /** The interview already started for this position in this tab, if any (its session id). */
  startedFor: (reqId: string) => string | undefined
  /** The candidate token for a session started in this tab; gone after a reload. */
  tokenFor: (sessionId: string) => string | undefined
  markStarted: (reqId: string, sessionId: string, token: string) => void
}

const ApplicationContext = createContext<ApplicationState | null>(null)

/** A random UUIDv4. crypto.randomUUID exists only on HTTPS or localhost, so an intranet
 * http:// host builds the same lowercase v4 form from crypto.getRandomValues. */
export function newRequestKey(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6]! & 0x0f) | 0x40 // version 4
  b[8] = (b[8]! & 0x3f) | 0x80 // RFC 4122 variant
  const hex = Array.from(b, x => x.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

/** `initialTokens` is for tests that open an interview directly; the app never passes it. */
export function ApplicationProvider({
  children,
  initialTokens = {},
}: {
  children: ReactNode
  initialTokens?: Record<string, string>
}) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  // Only session ids, no personal details: lets Back lead to "continue", not a second application.
  const [started, setStarted] = useState<Record<string, string>>({})
  // Candidate tokens by session id, in memory only (like the panel sign-in token). A reload
  // forgets them, so a reloaded interview cannot continue in that tab.
  const [tokens, setTokens] = useState<Record<string, string>>(initialTokens)
  const value = useMemo<ApplicationState>(
    () => ({
      draftFor: (reqId) => drafts[reqId],
      saveDraft: (reqId, draft) => {
        const requestKey = newRequestKey()
        setDrafts(prev => {
          const last = prev[reqId]
          if (last?.cv === draft.cv && JSON.stringify(last.candidate) === JSON.stringify(draft.candidate)) {
            return prev
          }
          return { ...prev, [reqId]: { ...draft, requestKey } }
        })
      },
      clearDrafts: () => setDrafts({}),
      startedFor: (reqId) => started[reqId],
      // Own keys only: a path like /interview/constructor must not find Object.prototype's.
      tokenFor: (sessionId) => (Object.hasOwn(tokens, sessionId) ? tokens[sessionId] : undefined),
      markStarted: (reqId, sessionId, token) => {
        setStarted((prev) => ({ ...prev, [reqId]: sessionId }))
        setTokens((prev) => ({ ...prev, [sessionId]: token }))
      },
    }),
    [drafts, started, tokens],
  )
  return <ApplicationContext.Provider value={value}>{children}</ApplicationContext.Provider>
}

export function useApplication(): ApplicationState {
  const state = useContext(ApplicationContext)
  if (state === null) throw new Error('useApplication must be used inside <ApplicationProvider>')
  return state
}
