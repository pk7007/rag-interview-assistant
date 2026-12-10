const dateFormat = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' })

/** "2026-12-08" -> "8 Dec 2026". Read as a local date, so it never shifts a day.
 *  An unreadable value is shown as it is instead of crashing the page. */
export function formatDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00`)
  return Number.isNaN(date.getTime()) ? iso : dateFormat.format(date)
}
