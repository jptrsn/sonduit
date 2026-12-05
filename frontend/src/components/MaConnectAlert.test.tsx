import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MaConnectAlert, {
  MA_CONNECTED_COPY,
  MA_CONNECT_LABEL,
  MA_DISCONNECT_LABEL,
  MA_AUTH_DOCS_URL,
  MA_NEEDS_REAUTH_COPY,
  MA_NOT_CONNECTED_COPY,
  maAlertState,
} from './MaConnectAlert'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'

// U05 (vitest): the three states of the credential surface, in the one component
// file U04 reserved for exactly this swap. Each state is pinned by what it OFFERS,
// not only by what it says — the Connect button's navigation target and the
// Disconnect POST are the parts a reader acts on.
//
// The harness sanity for every negative here is the sibling positive: the same
// testid queries prove the arms are render-gated by the status fields rather than
// always mounted (AGENTS.md's two-claim rule).

const CREATED_AT = '2026-12-05T09:00:00.000000Z'

function credentialStub(credential: StubResponse | { connected: boolean; created_at: string | null }) {
  const body: StubResponse = 'status' in credential ? credential : { status: 200, body: credential }
  return stubFetch((url): StubResponse =>
    url.includes('/api/ma/auth/credential') ? body : { status: 200, body: [] },
  )
}

function view(tokenSource: 'option' | 'signin' | 'none', needsReauth: boolean, onDisconnected?: () => void) {
  return (
    <ThemeProvider theme={createTheme()}>
      <MaConnectAlert tokenSource={tokenSource} needsReauth={needsReauth} onDisconnected={onDisconnected} />
    </ThemeProvider>
  )
}

// The stub's default window.location has no href setter; jsdom gives one, and the
// component assigns to it. Replace it per test so the assertion is about the URL the
// component chose, not about jsdom refusing to navigate.
let restoreLocation: (() => void) | null = null

function stubNavigation() {
  // jsdom refuses a real href navigation ("Not implemented: navigation"), so the
  // whole location object is replaced by a recorder (its `href` own-property is
  // non-configurable, so replacing the object is the only supported way). The
  // assertion is about the URL the COMPONENT chose, not about jsdom's policy.
  const navigated: string[] = []
  const original = Object.getOwnPropertyDescriptor(window, 'location')
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: {
      pathname: '/',
      get href() {
        return navigated.at(-1) ?? 'http://localhost/'
      },
      set href(value: string) {
        navigated.push(value)
      },
    },
  })
  restoreLocation = () => {
    if (original) Object.defineProperty(window, 'location', original)
  }
  return navigated
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  restoreLocation?.()
  restoreLocation = null
})

describe('maAlertState — the render decision (pure)', () => {
  it('maps the status fields to the four arms', () => {
    expect(maAlertState({ token_source: 'none', needs_reauth: false })).toBe('connect')
    expect(maAlertState({ token_source: 'signin', needs_reauth: false })).toBe('connected')
    expect(maAlertState({ token_source: 'option', needs_reauth: false })).toBe('hidden')
    // needs_reauth outranks the source: it is the one state the button can fix.
    expect(maAlertState({ token_source: 'signin', needs_reauth: true })).toBe('reauth')
    expect(maAlertState({ token_source: 'option', needs_reauth: true })).toBe('reauth')
  })
})

describe('MaConnectAlert — state 1: no token (token_source "none")', () => {
  it('renders the frozen copy plus the Connect button and the docs link', async () => {
    const navigated = stubNavigation()
    const { calls } = credentialStub({ connected: false, created_at: null })
    render(view('none', false))

    const alert = await screen.findByTestId('ma-not-connected-alert')
    // Literal copy, not the exported constant: an assertion against a value
    // imported FROM the component is circular — retyping the sentence there would
    // keep this green. The frozen U04 sentence is pinned verbatim (the same string
    // e2e/ma-status.spec.ts pins in the browser), and the exported constant is
    // pinned to the SAME literal below, so the two can never drift apart.
    expect(alert).toHaveTextContent(
      'Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings → Profile → Long-lived access token)',
    )
    expect(MA_NOT_CONNECTED_COPY).toBe(
      'Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings → Profile → Long-lived access token)',
    )
    expect(screen.getByTestId('ma-connect-button')).toHaveTextContent('Connect to Music Assistant')
    expect(MA_CONNECT_LABEL).toBe('Connect to Music Assistant')
    const link = screen.getByTestId('ma-auth-docs-link')
    expect(link).toHaveTextContent('docs/ma-auth.md')
    expect(link.getAttribute('href')).toBe(
      'https://github.com/jptrsn/sonduit/blob/develop/docs/ma-auth.md',
    )
    expect(MA_AUTH_DOCS_URL).toBe(
      'https://github.com/jptrsn/sonduit/blob/develop/docs/ma-auth.md',
    )
    // No credential request in this arm: the stamp belongs to Connected only, so
    // the Status page still makes exactly one status call on open.
    expect(calls.map((call) => call.url)).toEqual([])

    await userEvent.click(screen.getByTestId('ma-connect-button'))
    // The frozen navigation: apiUrl('/ma/auth/login') at the bare pathname, which
    // the browser follows to the backend's 302 toward MA's login page.
    expect(navigated.at(-1)).toBe('/api/ma/auth/login')
  })

  it('renders nothing for the option arm, and no second request is issued', async () => {
    const { calls } = credentialStub({ connected: true, created_at: CREATED_AT })
    const { container } = render(view('option', false))
    await waitFor(() => expect(container).toBeEmptyDOMElement())
    expect(screen.queryByTestId('ma-not-connected-alert')).toBeNull()
    expect(screen.queryByTestId('ma-connected-alert')).toBeNull()
    expect(calls.map((call) => call.url)).toEqual([])
  })
})

describe('MaConnectAlert — state 2: MA refused the stored credential', () => {
  it('offers the same Connect button with the re-entry copy', async () => {
    const navigated = stubNavigation()
    credentialStub({ connected: true, created_at: CREATED_AT })
    render(view('signin', true))

    const alert = await screen.findByTestId('ma-needs-reauth-alert')
    expect(alert).toHaveTextContent('Music Assistant refused the stored sign-in credential — sign in again')
    expect(MA_NEEDS_REAUTH_COPY).toBe(
      'Music Assistant refused the stored sign-in credential — sign in again',
    )
    // Not the frozen no-token sentence: an option token never reaches this arm, so
    // blaming MA_ACCESS_TOKEN here would point at the wrong fix.
    expect(alert).not.toHaveTextContent(MA_NOT_CONNECTED_COPY)
    await userEvent.click(screen.getByTestId('ma-connect-button'))
    expect(navigated.at(-1)).toBe('/api/ma/auth/login')
  })
})

describe('MaConnectAlert — state 3: connected', () => {
  it('shows the created_at stamp from GET /api/ma/auth/credential and disconnects', async () => {
    const { calls } = credentialStub({ connected: true, created_at: CREATED_AT })
    render(view('signin', false))

    const alert = await screen.findByTestId('ma-connected-alert')
    expect(alert).toHaveTextContent('Connected to Music Assistant by in-app sign-in')
    expect(MA_CONNECTED_COPY).toBe('Connected to Music Assistant by in-app sign-in')
    await waitFor(() =>
      expect(screen.getByTestId('ma-credential-created-at')).toHaveTextContent(CREATED_AT),
    )
    expect(screen.getByTestId('ma-disconnect-button')).toHaveTextContent('Disconnect')
    expect(MA_DISCONNECT_LABEL).toBe('Disconnect')
    expect(screen.getByTestId('ma-auth-docs-link')).toHaveAttribute('href', MA_AUTH_DOCS_URL)

    await userEvent.click(screen.getByTestId('ma-disconnect-button'))
    const disconnect = calls.find((call) => call.url === '/api/ma/auth/disconnect')
    expect(disconnect, 'the Disconnect action must POST the frozen route').toBeDefined()
    expect(disconnect?.init.method).toBe('POST')
    // Harness sanity: the stamp request is the other half of this arm.
    expect(calls.map((call) => call.url)).toContain('/api/ma/auth/credential')
  })

  it('asks the parent to refetch after a successful disconnect', async () => {
    credentialStub({ connected: true, created_at: CREATED_AT })
    const onDisconnected = vi.fn()
    render(view('signin', false, onDisconnected))
    await screen.findByTestId('ma-connected-alert')
    await userEvent.click(screen.getByTestId('ma-disconnect-button'))
    await waitFor(() => expect(onDisconnected).toHaveBeenCalledTimes(1))
  })

  it('renders an em dash rather than an error when the stamp route fails', async () => {
    credentialStub({ status: 500, body: { error: { type: 'http_error', detail: 'boom' } } })
    render(view('signin', false))
    await screen.findByTestId('ma-connected-alert')
    await waitFor(() => expect(screen.getByTestId('ma-credential-created-at')).toHaveTextContent('—'))
    // Existence came from the status route, so the arm stays Connected (the two
    // claims of the same fact, one of them unreadable, must not flip the state).
    expect(screen.queryByTestId('ma-not-connected-alert')).toBeNull()
  })

  it('surfaces a failed disconnect instead of pretending', async () => {
    const failing = stubFetch((url): StubResponse => {
      if (url.includes('/api/ma/auth/credential')) return { status: 200, body: { connected: true, created_at: CREATED_AT } }
      if (url.includes('/api/ma/auth/disconnect'))
        return { status: 500, body: { error: { type: 'http_error', detail: 'db locked' } } }
      return { status: 200, body: [] }
    })
    render(view('signin', false))
    await screen.findByTestId('ma-connected-alert')
    await userEvent.click(screen.getByTestId('ma-disconnect-button'))
    await waitFor(() => expect(screen.getByTestId('ma-disconnect-error')).toHaveTextContent('db locked'))
    expect(failing.calls.map((call) => call.url)).toContain('/api/ma/auth/disconnect')
  })
})
