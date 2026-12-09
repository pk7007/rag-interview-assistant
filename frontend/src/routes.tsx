import { Outlet, useParams, type RouteObject } from 'react-router'
import { InterviewPage } from '@/pages/InterviewPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PanelSessionsPage } from '@/pages/PanelSessionsPage'
import { ReportPage } from '@/pages/ReportPage'
import { SetupPage } from '@/pages/SetupPage'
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

/** Candidate screens at / and /interview/:id; panel screens under /panel behind the panel sign-in. */
export const routes: RouteObject[] = [
  { path: '/', element: <SetupPage /> },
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
