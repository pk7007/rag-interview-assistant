import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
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
  /** Call with any error from a panel request and the token it used. A 401 for the CURRENT
   *  sign-in returns to the sign-in form; a late 401 for an older sign-in is ignored. */
  handleAuthError: (err: unknown, tokenUsed: string) => boolean
  /** Register a score save, so signing out waits for it instead of cutting it off. */
  trackSave: (save: Promise<unknown>) => void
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
  // Refs so the callbacks below can stay stable (pages list them in effect dependencies).
  const currentToken = useRef<string | null>(null)
  const pendingSaves = useRef(new Set<Promise<unknown>>())

  const trackSave = useCallback((save: Promise<unknown>) => {
    pendingSaves.current.add(save)
    void save.finally(() => pendingSaves.current.delete(save))
  }, [])

  const signOut = useCallback(async () => {
    const token = currentToken.current
    // Let a score that is still saving finish with this sign-in before it is ended.
    await Promise.allSettled([...pendingSaves.current])
    currentToken.current = null
    setSession(null)
    setNotice(null)
    if (token === null) return
    try {
      await logout(token) // ends it on the server too, not just in this browser
    } catch {
      setNotice('Signed out here, but the server could not be reached. The sign-in expires on its own within 8 hours.')
    }
  }, [])

  const handleAuthError = useCallback((err: unknown, tokenUsed: string): boolean => {
    if (!(err instanceof ApiError) || err.status !== 401) return false
    if (tokenUsed !== currentToken.current) return true // an old sign-in: nothing to end
    currentToken.current = null
    setSession(null)
    setNotice('Your session has ended. Sign in again.')
    return true
  }, [])

  // Signing in swaps the form for the panel screen on the same URL, so the route change does
  // not move focus. Move it here, or keyboard and screen-reader users are left on <body>.
  const signedIn = session !== null
  const wasSignedIn = useRef(signedIn)
  useEffect(() => {
    if (signedIn && !wasSignedIn.current) {
      const main = document.getElementById('main')
      if (main && !main.contains(document.activeElement)) main.focus()
    }
    wasSignedIn.current = signedIn
  }, [signedIn])

  const value = useMemo(
    () =>
      session === null
        ? null
        : { ...session, signOut: () => void signOut(), handleAuthError, trackSave },
    [session, signOut, handleAuthError, trackSave],
  )

  if (value !== null) {
    return <PanelContext.Provider value={value}>{children}</PanelContext.Provider>
  }
  return (
    <SignInForm
      notice={notice}
      onSignedIn={(token, panelist) => {
        currentToken.current = token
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
  const usernameRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)

  // After "session ended" (or on arrival), start keyboard users in the username field.
  useEffect(() => {
    usernameRef.current?.focus()
  }, [])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (checking) return
    if (username.trim() === '' || password === '') {
      setError('Enter your username and password.')
      return
    }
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
      passwordRef.current?.focus() // focus stays in the form, ready for another try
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
          <p role="alert" className="border-l-2 border-ink px-4 py-2 text-sm text-ink">
            {notice}
          </p>
        ) : null}
        <div className="space-y-5">
          <div className="space-y-2">
            <Label htmlFor="panel-username" className="text-base font-medium">
              Username
            </Label>
            <Input
              ref={usernameRef}
              id="panel-username"
              aria-describedby={error ? 'panel-signin-error' : undefined}
              aria-invalid={error ? true : undefined}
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
              ref={passwordRef}
              id="panel-password"
              aria-describedby={error ? 'panel-signin-error' : undefined}
              aria-invalid={error ? true : undefined}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="h-11 rounded-sm border-input-border bg-surface"
            />
          </div>
        </div>
        {error ? (
          <div id="panel-signin-error">
            <ErrorNotice message={error} tone="panel" />
          </div>
        ) : null}
        <Button
          type="submit"
          aria-disabled={checking || undefined}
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
