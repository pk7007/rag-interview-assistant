import type { ComponentType } from 'react'
import { Navigate, Outlet, useParams, type RouteObject } from 'react-router'
import { ApplicationProvider } from '@/candidate/application'
import { CandidateFormPage } from '@/pages/CandidateFormPage'
import { InterviewPage } from '@/pages/InterviewPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PanelCandidatesPage } from '@/pages/PanelCandidatesPage'
import { DiscoveryPage } from '@/pages/DiscoveryPage'
import { PanelSessionsPage } from '@/pages/PanelSessionsPage'
import { PositionDetailsPage } from '@/pages/PositionDetailsPage'
import { PositionsPage } from '@/pages/PositionsPage'
import { ReportPage } from '@/pages/ReportPage'
import { SuggestionsPage } from '@/pages/SuggestionsPage'
import { PanelGate } from '@/panel/PanelAuth'
import { RouteEffects } from '@/components/RouteEffects'

// key={sessionId}: moving to another session remounts the page, so no question, report or
// error from the previous session can stay on screen.
function InterviewRoute() {
  const { sessionId } = useParams()
  return <InterviewPage key={sessionId} />
}

function ReportRoute() {
  const { sessionId } = useParams()
  return <ReportPage key={sessionId} />
}

// The same for positions: moving from one position to another remounts the page, so no job
// description, topics or half-typed form from the previous position can stay on screen.
function ByPosition({ page: Page }: { page: ComponentType }) {
  const { reqId } = useParams()
  return <Page key={reqId} />
}

/**
 * Candidate: open positions (/), details, the form, prepare, then the interview.
 * The form is held in memory by ApplicationProvider across those steps (and the interview).
 * Panel screens live under /panel, behind the panel sign-in.
 */
export const routes: RouteObject[] = [
  {
    // Names the tab and moves focus to <main> on every navigation (all routes below).
    element: <RouteEffects />,
    children: [
      {
        element: (
          <ApplicationProvider>
            <Outlet />
          </ApplicationProvider>
        ),
        children: [
          { path: '/', element: <PositionsPage /> },
          { path: '/positions/:reqId', element: <ByPosition page={PositionDetailsPage} /> },
          { path: '/apply/:reqId', element: <ByPosition page={CandidateFormPage} /> },
          { path: '/prepare/:reqId', element: <ByPosition page={SuggestionsPage} /> },
          // Inside the provider too, so it stays mounted and remembers which rounds were started
          // (Back from the interview then offers "continue", not a second application).
          { path: '/interview/:sessionId', element: <InterviewRoute /> },
        ],
      },
      {
        path: '/panel',
        element: (
          <PanelGate>
            <Outlet />
          </PanelGate>
        ),
        children: [
          { index: true, element: <PanelSessionsPage /> },
          { path: 'candidates', element: <PanelCandidatesPage /> },
          // The old answer search (replaced 2026-12-24): bookmarks land on the candidate list.
          { path: 'search', element: <Navigate to="/panel/candidates" replace /> },
          { path: 'discover', element: <DiscoveryPage /> },
          { path: ':sessionId', element: <ReportRoute /> },
        ],
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]
