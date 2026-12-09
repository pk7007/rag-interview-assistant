import { createContext, useContext, useState, type FormEvent, type ReactNode } from 'react'
import { ApiError, listSessions } from '@/api/client'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

// The panel token lives in React memory only: never in localStorage, sessionStorage or a cookie.
// Reloading the page asks for it again. That is deliberate for a shared interview machine.
interface PanelTokenValue {
  token: string
  signOut: () => void
}

const PanelTokenContext = createContext<PanelTokenValue | null>(null)

export function usePanelToken(): PanelTokenValue {
  const value = useContext(PanelTokenContext)
  if (value === null) throw new Error('usePanelToken must be used inside <PanelGate>')
  return value
}

/** Shows a token prompt until a valid panel token is entered, then renders the panel screens. */
export function PanelGate({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (checking || draft === '') return
    setChecking(true)
    setError(null)
    try {
      await listSessions(draft) // cheapest panel call: proves the token works
      setToken(draft)
      setDraft('')
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setError('That panel token is not correct.')
      else setError(err instanceof ApiError ? err.message : 'The token could not be checked.')
    } finally {
      setChecking(false)
    }
  }

  if (token !== null) {
    return (
      <PanelTokenContext.Provider value={{ token, signOut: () => setToken(null) }}>
        {children}
      </PanelTokenContext.Provider>
    )
  }

  return (
    <PanelLayout>
      <form onSubmit={onSubmit} className="max-w-[420px] space-y-8">
        <div className="space-y-3">
          <Eyebrow>Panel access</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Panel review
          </h1>
          <p className="text-ink-muted">
            Reports show AI scoring notes, so they are for the interview panel only. Enter the
            panel token from the project&apos;s <span className="font-mono text-sm">.env</span>{' '}
            file.
          </p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="panel-token" className="text-base font-medium">
            Panel token
          </Label>
          <Input
            id="panel-token"
            type="password"
            autoComplete="off"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            className="h-11 rounded-sm border-input-border bg-surface"
          />
        </div>
        {error ? <ErrorNotice message={error} tone="panel" /> : null}
        <Button type="submit" disabled={checking || draft === ''} className="h-11 rounded-sm px-5">
          {checking ? 'Checking…' : 'Open panel'}
        </Button>
      </form>
    </PanelLayout>
  )
}
