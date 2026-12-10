const dateFormat = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' })

/** "2026-12-08" -> "8 Dec 2026". Read as a local date, so it never shifts a day. */
export function formatDate(iso: string): string {
  return dateFormat.format(new Date(`${iso}T00:00:00`))
}
