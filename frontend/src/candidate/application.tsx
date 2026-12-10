import { createContext, useContext, useMemo, useState, type ReactNode } from 'react'
import type { CandidateIn } from '@/api/types'

// The application form lives in memory only, from "Your details" to "Start technical round".
// It is not put in localStorage or the URL, so personal details are not left in the browser.

interface ApplicationState {
  /** The form already filled in for this position, if any. */
  draftFor: (reqId: string) => CandidateIn | undefined
  saveDraft: (reqId: string, candidate: CandidateIn) => void
  clearDrafts: () => void
}

const ApplicationContext = createContext<ApplicationState | null>(null)

export function ApplicationProvider({ children }: { children: ReactNode }) {
  const [drafts, setDrafts] = useState<Record<string, CandidateIn>>({})
  const value = useMemo<ApplicationState>(
    () => ({
      draftFor: (reqId) => drafts[reqId],
      saveDraft: (reqId, candidate) => setDrafts((prev) => ({ ...prev, [reqId]: candidate })),
      clearDrafts: () => setDrafts({}),
    }),
    [drafts],
  )
  return <ApplicationContext.Provider value={value}>{children}</ApplicationContext.Provider>
}

export function useApplication(): ApplicationState {
  const state = useContext(ApplicationContext)
  if (state === null) throw new Error('useApplication must be used inside <ApplicationProvider>')
  return state
}
