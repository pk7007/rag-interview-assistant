const APP = 'Interview Beacon'

/** The browser tab title for a path, so each screen is named for tabs, history and screen readers. */
export function pageTitle(pathname: string): string {
  const [first = '', second] = pathname.split('/').filter(Boolean)
  const name: Record<string, string> = {
    '': 'Open positions',
    positions: 'Position details',
    apply: 'Apply',
    prepare: 'Prepare',
    interview: 'Technical round',
  }
  if (first === 'panel') return `${second ? 'Interview report' : 'Sessions'} · Panel · ${APP}`
  return `${name[first] ?? 'Page not found'} · ${APP}`
}
