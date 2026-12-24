const APP = 'Interview Beacon'

// Each route's title and how many path segments it has, e.g. /apply/:reqId has 2. Matching the
// count too means /interview (no id) is titled "Page not found", like the page it shows.
const CANDIDATE: Record<string, [title: string, segments: number]> = {
  positions: ['Position details', 2],
  apply: ['Apply', 2],
  prepare: ['Prepare', 2],
  interview: ['Technical round', 2],
}

/** The browser tab title for a path, so each screen is named for tabs, history and screen readers. */
export function pageTitle(pathname: string): string {
  const parts = pathname.split('/').filter(Boolean)
  const [first] = parts
  if (parts.length === 0) return `Open positions · ${APP}`
  if (first === 'panel' && parts.length <= 2) {
    const page = parts.length === 1 ? 'Sessions'
      : parts[1] === 'candidates' || parts[1] === 'search' ? 'Candidates' // search redirects here
      : parts[1] === 'discover' ? 'Compare applications'
      : 'Interview report'
    return `${page} · Panel · ${APP}`
  }
  const route = first === undefined ? undefined : CANDIDATE[first]
  if (route && route[1] === parts.length) return `${route[0]} · ${APP}`
  return `Page not found · ${APP}`
}
