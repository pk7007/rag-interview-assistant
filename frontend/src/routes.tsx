import { Outlet, type RouteObject } from 'react-router'
import { InterviewPage } from '@/pages/InterviewPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PanelSessionsPage } from '@/pages/PanelSessionsPage'
import { ReportPage } from '@/pages/ReportPage'
import { SetupPage } from '@/pages/SetupPage'
import { PanelGate } from '@/panel/PanelToken'

/** Candidate screens at / and /interview/:id; panel screens under /panel behind the token gate. */
export const routes: RouteObject[] = [
  { path: '/', element: <SetupPage /> },
  { path: '/interview/:sessionId', element: <InterviewPage /> },
  {
    path: '/panel',
    element: (
      <PanelGate>
        <Outlet />
      </PanelGate>
    ),
    children: [
      { index: true, element: <PanelSessionsPage /> },
      { path: ':sessionId', element: <ReportPage /> },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
]
