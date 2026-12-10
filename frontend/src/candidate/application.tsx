import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'
import type { CandidateIn } from '@/api/types'

// The application form and the chosen CV live in memory only, from "Your details" to "Start
// technical round". Nothing goes in localStorage or the URL, so personal details are not left
// in the browser.

/** One filled-in application: the form fields plus the CV file. */
export interface Draft {
  candidate: CandidateIn
  cv: File
}

interface ApplicationState {
  /** The application already filled in for this position, if any. */
  draftFor: (reqId: string) => Draft | undefined
  saveDraft: (reqId: string, draft: Draft) => void
  clearDrafts: () => void
  /** The interview already started for this position in this tab, if any (its session id). */
  startedFor: (reqId: string) => string | undefined
  markStarted: (reqId: string, sessionId: string) => void
}

const ApplicationContext = createContext<ApplicationState | null>(null)

export function ApplicationProvider({ children }: { children: ReactNode }) {
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  // Only session ids, no personal details: lets Back lead to "continue", not a second application.
  const [started, setStarted] = useState<Record<string, string>>({})
  const value = useMemo<ApplicationState>(
    () => ({
      draftFor: (reqId) => drafts[reqId],
      saveDraft: (reqId, draft) => setDrafts((prev) => ({ ...prev, [reqId]: draft })),
      clearDrafts: () => setDrafts({}),
      startedFor: (reqId) => started[reqId],
      markStarted: (reqId, sessionId) => setStarted((prev) => ({ ...prev, [reqId]: sessionId })),
    }),
    [drafts, started],
  )
  return <ApplicationContext.Provider value={value}>{children}</ApplicationContext.Provider>
}

export function useApplication(): ApplicationState {
  const state = useContext(ApplicationContext)
  if (state === null) throw new Error('useApplication must be used inside <ApplicationProvider>')
  return state
}
