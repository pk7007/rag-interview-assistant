import { describe, expect, it } from 'vitest'
import { pageTitle } from './pageTitle'

describe('pageTitle', () => {
  it.each([
    ['/', 'Open positions · Interview Beacon'],
    ['/positions/REQ-1', 'Position details · Interview Beacon'],
    ['/apply/REQ-1', 'Apply · Interview Beacon'],
    ['/prepare/REQ-1', 'Prepare · Interview Beacon'],
    ['/interview/abc', 'Technical round · Interview Beacon'],
    ['/panel', 'Sessions · Panel · Interview Beacon'],
    ['/panel/abc', 'Interview report · Panel · Interview Beacon'],
    ['/panel/search', 'Search answers · Panel · Interview Beacon'],
    ['/nope', 'Page not found · Interview Beacon'],
    ['/interview', 'Page not found · Interview Beacon'],
    ['/positions', 'Page not found · Interview Beacon'],
    ['/panel/a/b', 'Page not found · Interview Beacon'],
    ['/apply/REQ-1/extra', 'Page not found · Interview Beacon'],
  ])('%s', (path, title) => {
    expect(pageTitle(path)).toBe(title)
  })
})
