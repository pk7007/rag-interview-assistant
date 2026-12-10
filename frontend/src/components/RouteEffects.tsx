import { useEffect, useRef } from 'react'
import { Outlet, useLocation } from 'react-router'
import { pageTitle } from '@/lib/pageTitle'

/**
 * Runs on every route change: names the tab, and moves keyboard and screen-reader focus to the
 * new page's <main> so the change is announced. A page that already put focus inside <main>
 * (the interview heading, the sign-in field) keeps it. The first load is left alone.
 */
export function RouteEffects() {
  const { pathname } = useLocation()
  const firstRender = useRef(true)

  useEffect(() => {
    document.title = pageTitle(pathname)
    if (firstRender.current) {
      firstRender.current = false
      return
    }
    const main = document.getElementById('main')
    if (main && !main.contains(document.activeElement)) main.focus()
  }, [pathname])

  return <Outlet />
}
