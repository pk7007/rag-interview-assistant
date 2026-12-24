import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, discoverApplications, discoveryJobs, setShortlisted } from '@/api/client'
import type { ApplicationEvidence, DiscoveryResults, Job } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PanelUserBar, usePanel } from '@/panel/PanelAuth'

const PAGE = 10
const link = 'text-sm font-medium underline underline-offset-4'
const checkbox = 'flex items-center gap-2 text-sm font-medium min-h-10 cursor-pointer'

export function DiscoveryPage() {
  const { token, handleAuthError } = usePanel()
  const [jobs, setJobs] = useState<Job[] | null>(null)
  const [retry, setRetry] = useState(0)
  const [req, setReq] = useState('')
  const [query, setQuery] = useState('')
  const [savedOnly, setSavedOnly] = useState(false)
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<DiscoveryResults | null>(null)
  const [selection, setSelection] = useState<ApplicationEvidence[]>([])
  const [comparing, setComparing] = useState(false)
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    discoveryJobs(token).then(rows => {
      if (!cancelled) setJobs(rows)
    }).catch(err => {
      if (!cancelled && !handleAuthError(err, token)) setError('Positions could not be loaded.')
    })
    return () => { cancelled = true }
  }, [token, handleAuthError, retry])

  function reset() {
    setData(null)
    setSelection([])
    setComparing(false)
    setError(null)
  }

  async function search(start: number) {
    setPending('search')
    setError(null)
    try {
      const page = await discoverApplications(token, req, query, savedOnly, start)
      setData(page)
      setOffset(start)
      setComparing(false)
      setSelection(current => current.map(row =>
        page.results.find(hit => hit.session_id === row.session_id) ?? row))
    } catch (err) {
      if (!handleAuthError(err, token)) setError(err instanceof ApiError ? err.message : 'Search failed. Try again.')
      setData(null)
    } finally {
      setPending(null)
    }
  }

  async function toggle(row: ApplicationEvidence) {
    if (!data || pending) return
    setError(null)
    setPending(row.session_id)
    try {
      const { selected } = await setShortlisted(token, row.session_id, !row.shortlisted)
      const removed = savedOnly && !selected
      const update = (rows: ApplicationEvidence[]) => rows.flatMap(item =>
        item.session_id !== row.session_id ? [item] : removed ? [] : [{ ...item, shortlisted: selected }])
      const next = update(selection)
      setSelection(next)
      if (next.length < 2) setComparing(false)
      if (removed) {
        await search(data.total <= offset + 1 ? Math.max(0, offset - PAGE) : offset)
      } else {
        setData({ ...data, results: update(data.results) })
      }
    } catch (err) {
      if (!handleAuthError(err, token)) setError(err instanceof ApiError ? err.message : 'Shortlist change failed.')
    } finally {
      setPending(null)
    }
  }

  // No "evidence only" filter (P06): search can miss real skills, so every application stays
  // listed, newest first, and an empty match says "review the original application".
  const rows = comparing ? selection : (data?.results ?? [])
  const busy = pending !== null

  return <PanelLayout actions={<PanelUserBar><Link className={link} to="/panel">All sessions</Link></PanelUserBar>}>
    <div className="space-y-6">
      <header className="space-y-2">
        <Eyebrow>Panel review</Eyebrow>
        <h1 className="text-[2rem] font-semibold leading-tight">Compare applications</h1>
        <p className="max-w-[74ch] text-ink-muted">Review masked CV and interview excerpts for one position, newest applications first.
          Missing evidence does not mean a skill is absent. Verify the source before adding someone to your personal shortlist.</p>
      </header>
      {jobs === null ? error
        ? <Button onClick={() => { setError(null); setRetry(retry + 1) }}>Retry loading positions</Button>
        : <p role="status">Loading positions…</p>
        : jobs.length === 0 ? <p>No positions are assigned to you on this job board. Ask your panel administrator to check your assignments.</p> :
        <form role="search" onSubmit={event => {
          event.preventDefault()
          if (busy || !req) return
          reset()
          void search(0)
        }}>
          <fieldset disabled={busy} className="min-w-0 space-y-3 border-y border-hairline py-5">
            <div className="grid gap-4 md:grid-cols-2">
              <div className="min-w-0 space-y-2">
                <Label htmlFor="posting">Position</Label>
                <select required id="posting" className="h-10 w-full rounded-sm border border-input-border bg-surface px-2 text-sm"
                  value={req} onChange={e => { setReq(e.target.value); reset() }}>
                  <option value="">Choose an open or closed position</option>
                  {jobs.map(job => <option key={job.req_id} value={job.req_id}>{job.title} · {job.req_id}</option>)}
                </select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="technical">Skill or topic (optional)</Label>
                <Input id="technical" className="h-10" maxLength={200} value={query} onChange={e => {
                  setQuery(e.target.value); reset()
                }} placeholder="Leave blank to use the job requirements" />
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className={checkbox}><input type="checkbox" checked={savedOnly} onChange={e => {
                setSavedOnly(e.target.checked); reset()
              }} />My shortlist only</label>
              <Button type="submit" className="h-10 rounded-sm px-5">{query.trim() ? 'Find evidence' : 'Review job requirements'}</Button>
            </div>
          </fieldset>
        </form>}
      {error && <ErrorNotice tone="panel" message={error} />}
      {pending === 'search' && <p role="status">Checking CVs and interview answers…</p>}
      {data && pending !== 'search' && <section aria-label="Applications" className="space-y-4">
        {!data.requirements.length && <p role="status">No searchable terms remain after masking. Try a technical term or leave the field blank for the job requirements.</p>}
        {data.requirements.length > 0 && <details className="text-sm">
          <summary className="cursor-pointer font-medium">Search criteria ({data.requirements.length})</summary>
          <ul className="list-disc space-y-1 pt-2 pl-5 wrap-anywhere">{data.requirements.map(r => <li key={r}>{r}</li>)}</ul>
        </details>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 role="status" className="text-lg font-semibold">{comparing ? 'Side by side' :
            data.total ? `Applications ${offset + 1}–${offset + data.results.length} of ${data.total}` :
              !data.requirements.length ? 'Check search terms' : savedOnly ? 'Your shortlist is empty for this position.' : 'No applications for this position.'}</h2>
        </div>
        {data.total > 1 && <div className="flex flex-wrap items-center gap-3">
          <Button variant="outline" disabled={busy || selection.length < 2} onClick={() => setComparing(!comparing)}>
            {comparing ? 'Back to results' : `Compare (${selection.length}/3)`}
          </Button>
          {selection.length ? <button className={link} disabled={busy} onClick={() => {
            setSelection([]); setComparing(false)
          }}>Clear selection</button> : <p className="text-sm text-ink-muted">Choose two or three applications across pages.</p>}
        </div>}
        <div className={comparing ? selection.length === 2 ? 'grid gap-4 md:grid-cols-2' : 'grid gap-4 md:grid-cols-3' : 'space-y-4'}>
          {rows.map(row => {
            const id = row.session_id
            const selected = selection.some(item => item.session_id === id)
            return <article key={id}
              style={comparing ? { gridRow: 'span ' + (data.requirements.length + 1) } : undefined}
              className={'min-w-0 space-y-4 rounded-md border border-hairline bg-surface p-5 wrap-anywhere ' +
                (comparing ? 'md:grid md:grid-rows-subgrid md:space-y-0' : '')}>
              <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-semibold">{row.candidate_name}</h3>
                  <p className="text-sm text-ink-muted">{row.experience} experience · {row.cv_status === 'disabled'
                    ? 'CV search disabled by administrator' : row.cv_status === 'timeout'
                      ? 'CV search timed out. Retry the search.' : 'CV ' + row.cv_status}</p>
                  {row.cv_limited && <p className="text-sm">CV search reached its text or passage limit. Check the full document in the report.</p>}
                </div>
                <Link className={link} to={'/panel/' + id}>Open report</Link>
              </div>
              {row.skills.length > 0 && <p className="text-sm"><strong>CV terms </strong>{row.skills.join(' · ')}</p>}
              <div className="flex flex-wrap items-center gap-4">
                {!comparing && <label className={checkbox}><input type="checkbox" checked={selected}
                  disabled={busy || (!selected && selection.length >= 3)} onChange={() => {
                    setSelection(selected ? selection.filter(item => item.session_id !== id) : [...selection, row])
                  }} />Compare<span className="sr-only"> {row.candidate_name}</span></label>}
                <Button variant={row.shortlisted ? 'secondary' : 'outline'} disabled={busy} onClick={() => void toggle(row)}>
                  {pending === id ? 'Saving…' : row.shortlisted ? 'Remove from shortlist' : 'Add to shortlist'}
                </Button>
              </div>
              </div>
              {!comparing && row.evidence.length === 0 && <p className="text-sm text-ink-muted">No matching excerpts. Review the original application.</p>}
              {data.requirements.map((requirement, i) => {
                const excerpts = row.evidence.filter(item => item.requirement === requirement)
                if (!comparing && !excerpts.length) return null
                return <section key={i} className="space-y-2 border-t border-hairline pt-3 text-sm">
                  <h4 className="font-semibold">{requirement}</h4>
                  {!excerpts.length && <p className="text-ink-muted">No excerpt found. Check the source.</p>}
                  {excerpts.map(item => <div key={item.source} className="space-y-1">
                    <p className="text-ink-muted">{item.source}</p>
                    <blockquote className="border-l-2 border-input-border pl-3">{item.quote}</blockquote>
                  </div>)}
                </section>
              })}
            </article>
          })}
        </div>
        {!comparing && data.total > PAGE && <nav aria-label="Application pages" className="flex justify-between">
          <Button variant="outline" disabled={busy || !offset} onClick={() => void search(offset - PAGE)}>Previous page</Button>
          <Button variant="outline" disabled={busy || offset + PAGE >= data.total} onClick={() => void search(offset + PAGE)}>Next page</Button>
        </nav>}
      </section>}
    </div>
  </PanelLayout>
}
