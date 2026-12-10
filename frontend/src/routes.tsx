import { Outlet, useParams, type RouteObject } from 'react-router'
import { ApplicationProvider } from '@/candidate/application'
import { CandidateFormPage } from '@/pages/CandidateFormPage'
import { InterviewPage } from '@/pages/InterviewPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PanelSessionsPage } from '@/pages/PanelSessionsPage'
import { PositionDetailsPage } from '@/pages/PositionDetailsPage'
import { PositionsPage } from '@/pages/PositionsPage'
import { ReportPage } from '@/pages/ReportPage'
import { SuggestionsPage } from '@/pages/SuggestionsPage'
import { PanelGate } from '@/panel/PanelAuth'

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

/**
 * Candidate: open positions (/), details, the form, prepare, then the interview.
 * The form is held in memory by ApplicationProvider across those steps only.
 * Panel screens live under /panel, behind the panel sign-in.
 */
export const routes: RouteObject[] = [
  {
    element: (
      <ApplicationProvider>
        <Outlet />
      </ApplicationProvider>
    ),
    children: [
      { path: '/', element: <PositionsPage /> },
      { path: '/positions/:reqId', element: <PositionDetailsPage /> },
      { path: '/apply/:reqId', element: <CandidateFormPage /> },
      { path: '/prepare/:reqId', element: <SuggestionsPage /> },
    ],
  },
  { path: '/interview/:sessionId', element: <InterviewRoute /> },
  {
    path: '/panel',
    element: (
      <PanelGate>
        <Outlet />
      </PanelGate>
    ),
    children: [
      { index: true, element: <PanelSessionsPage /> },
      { path: ':sessionId', element: <ReportRoute /> },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
]
