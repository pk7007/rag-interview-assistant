import { createContext, useCallback, useContext, useState, type FormEvent, type ReactNode } from 'react'
import { ApiError, login, logout } from '@/api/client'
import type { PanelistOut } from '@/api/types'
import { ErrorNotice } from '@/components/ErrorNotice'
import { Eyebrow, PanelLayout } from '@/components/Layout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

// The sign-in token lives in React memory only: never in localStorage, sessionStorage or a
// cookie. Reloading the page asks for the password again. That is deliberate for a shared
// interview machine.
interface PanelSession {
  token: string
  panelist: PanelistOut
  signOut: () => void
  /** Call with any error from a panel request: a 401 returns to the sign-in form. */
  handleAuthError: (err: unknown) => boolean
}

const PanelContext = createContext<PanelSession | null>(null)

export function usePanel(): PanelSession {
  const value = useContext(PanelContext)
  if (value === null) throw new Error('usePanel must be used inside <PanelGate>')
  return value
}

/** Shows the sign-in form until a panelist signs in, then renders the panel screens. */
export function PanelGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<{ token: string; panelist: PanelistOut } | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  function signOut() {
    if (session) void logout(session.token).catch(() => undefined) // ends it on the server too
    setSession(null)
    setNotice(null)
  }

  // useCallback: pages list this in effect dependencies, so it must not change every render.
  const handleAuthError = useCallback((err: unknown): boolean => {
    if (!(err instanceof ApiError) || err.status !== 401) return false
    setSession(null)
    setNotice('Your session has ended. Sign in again.')
    return true
  }, [])

  if (session !== null) {
    return (
      <PanelContext.Provider value={{ ...session, signOut, handleAuthError }}>
        {children}
      </PanelContext.Provider>
    )
  }
  return (
    <SignInForm
      notice={notice}
      onSignedIn={(token, panelist) => {
        setNotice(null)
        setSession({ token, panelist })
      }}
    />
  )
}

function SignInForm({
  notice,
  onSignedIn,
}: {
  notice: string | null
  onSignedIn: (token: string, panelist: PanelistOut) => void
}) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (checking || username === '' || password === '') return
    setChecking(true)
    setError(null)
    try {
      const result = await login(username, password)
      setPassword('')
      onSignedIn(result.token, result.panelist)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'login_failed') {
        setError('That username or password is not correct.')
      } else if (err instanceof ApiError && err.code === 'account_locked') {
        setError('Too many wrong passwords. Wait 15 minutes, then try again.')
      } else {
        setError(err instanceof ApiError ? err.message : 'Sign-in could not be checked.')
      }
      setPassword('')
    } finally {
      setChecking(false)
    }
  }

  return (
    <PanelLayout>
      <form onSubmit={onSubmit} className="max-w-[420px] space-y-8">
        <div className="space-y-3">
          <Eyebrow>Panel access</Eyebrow>
          <h1 className="text-[2rem] leading-tight font-semibold text-balance tracking-[-0.01em]">
            Panel sign-in
          </h1>
          <p className="text-ink-muted">
            Reports show AI scoring notes, so they are for the interview panel only. Accounts are
            created by the project admin.
          </p>
        </div>
        {notice ? (
          <p role="status" className="border-l-2 border-ink px-4 py-2 text-sm text-ink">
            {notice}
          </p>
        ) : null}
        <div className="space-y-5">
          <div className="space-y-2">
            <Label htmlFor="panel-username" className="text-base font-medium">
              Username
            </Label>
            <Input
              id="panel-username"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="h-11 rounded-sm border-input-border bg-surface"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="panel-password" className="text-base font-medium">
              Password
            </Label>
            <Input
              id="panel-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="h-11 rounded-sm border-input-border bg-surface"
            />
          </div>
        </div>
        {error ? <ErrorNotice message={error} tone="panel" /> : null}
        <Button
          type="submit"
          disabled={checking || username === '' || password === ''}
          className="h-11 rounded-sm px-5"
        >
          {checking ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </PanelLayout>
  )
}

/** Header actions on every panel page: who is signed in, and a sign-out button. */
export function PanelUserBar({ children }: { children?: ReactNode }) {
  const { panelist, signOut } = usePanel()
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {children}
      <span className="text-sm text-ink-muted">
        Signed in as <span className="font-medium text-ink">{panelist.display_name}</span>
      </span>
      <Button variant="outline" onClick={signOut} className="h-9 rounded-sm border-input-border">
        Sign out
      </Button>
    </div>
  )
}
