import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StatusView } from './StatusView'
import { MA_AUTH_DOCS_URL, MA_NOT_CONNECTED_COPY } from '../components/MaConnectAlert'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import type { MaStatus } from '../lib/types'

// U04 build step 2 (vitest): the Status view's loading/success/no-token states.
// The completion criterion is the WARNING ARM — "the no-token Alert renders when
// token_source == 'none' and links the docs" — so both arms of the render
// decision are pinned, not just the happy path: an always-visible or
// never-visible Alert must go red here. The copy is asserted against the
// constants the component renders (the frozen contract's exact sentence lives in
// MaConnectAlert.tsx), so a rewording cannot silently satisfy a restated literal.
//
// Invariant 14's URL proof for this call lives in lib/api.test.ts (the
// getMaStatus ingress-shape pins), not here — this file renders the view against
// a fetch stub and asserts what the reader sees.

const CONNECTED: MaStatus = {
  token_present: true,
  token_source: 'option',
  base_url: 'http://homeassistant:2291',
  stream_base_url: 'http://homeassistant:2293',
  needs_reauth: false,
}

const NOT_CONNECTED: MaStatus = {
  token_present: false,
  token_source: 'none',
  base_url: 'http://homeassistant:2291',
  stream_base_url: null,
  needs_reauth: false,
}

function statusStub(body: MaStatus | StubResponse) {
  const response: StubResponse = 'status' in body ? body : { status: 200, body }
  return stubFetch((url): StubResponse =>
    url.includes('/api/ma/status') ? response : { status: 200, body: [] },
  )
}

function view() {
  return (
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <StatusView />
      </MemoryRouter>
    </ThemeProvider>
  )
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('StatusView — success arm (criterion: shows the state)', () => {
  it('renders the token state, base_url and stream_base_url from GET /api/ma/status', async () => {
    const { calls } = statusStub(CONNECTED)
    render(view())

    await screen.findByTestId('ma-status-card')
    // Exactly one status fetch on open (no polling: the values are process env).
    expect(calls.map((call) => call.url)).toEqual(['/api/ma/status'])
    expect(screen.getByTestId('status-value-token')).toHaveTextContent('present (option)')
    expect(screen.getByTestId('status-value-base-url')).toHaveTextContent('http://homeassistant:2291')
    expect(screen.getByTestId('status-value-stream-base-url')).toHaveTextContent(
      'http://homeassistant:2293',
    )
    // Harness sanity (AGENTS.md two-claim rule): the warning arm must be absent
    // HERE specifically — the same assertion that proves presence in the next
    // block proves it is render-gated rather than always mounted.
    expect(screen.queryByTestId('ma-not-connected-alert')).toBeNull()
  })

  it('renders the em dash for a null stream_base_url, not an empty string or "null"', async () => {
    statusStub({ ...CONNECTED, stream_base_url: null })
    render(view())
    await screen.findByTestId('ma-status-card')
    expect(screen.getByTestId('status-value-stream-base-url')).toHaveTextContent('—')
  })
})

describe('StatusView — no-token warning arm (frozen contract)', () => {
  it('shows the frozen Alert copy with the docs link when token_source is "none"', async () => {
    statusStub(NOT_CONNECTED)
    render(view())

    const alert = await screen.findByTestId('ma-not-connected-alert')
    expect(alert).toHaveTextContent(MA_NOT_CONNECTED_COPY)
    const link = screen.getByTestId('ma-auth-docs-link')
    expect(link).toHaveTextContent('docs/ma-auth.md')
    // The target: docs/ma-auth.md, addressable from a browser (the image does not
    // serve the repo's docs/, so the GitHub blob URL is the pin, asserted to still
    // name the frozen doc).
    expect(link.getAttribute('href')).toBe(MA_AUTH_DOCS_URL)
    expect(MA_AUTH_DOCS_URL).toContain('docs/ma-auth.md')
    // The state rows are still honest in this arm: not set (none), and the null
    // stream URL renders its em dash rather than vanishing.
    expect(screen.getByTestId('status-value-token')).toHaveTextContent('not set (none)')
    expect(screen.getByTestId('status-value-stream-base-url')).toHaveTextContent('—')
  })

  it('hides the Alert for the "option" arm even when token_present is reported true', async () => {
    statusStub(CONNECTED)
    render(view())
    await screen.findByTestId('ma-status-card')
    expect(screen.queryByTestId('ma-not-connected-alert')).toBeNull()
  })

  it('does not render the Alert for a non-"none" source even with token_present false', async () => {
    // The render decision is the literal comparison token_source === 'none', so a
    // token_present: false paired with a non-"none" source (U05's future "signin"
    // arriving at an U04 SPA) must NOT render this Alert — U05 owns that arm's
    // component. token_present is display data; token_source drives behaviour.
    statusStub({ ...NOT_CONNECTED, token_source: 'signin' })
    render(view())
    await screen.findByTestId('ma-status-card')
    expect(screen.queryByTestId('ma-not-connected-alert')).toBeNull()
  })
})

describe('StatusView — loading + failure arms', () => {
  it('shows a loading line first and replaces it with the card', async () => {
    // A deferred the test resolves by hand: the view must have a real pending
    // request to be in the loading arm (the stub-fetch helpers resolve
    // synchronously, which would let the card paint inside the first act()).
    let release!: () => void
    const pending = new Promise<Response>((resolve) => {
      release = () =>
        resolve(
          new Response(JSON.stringify(CONNECTED), {
            status: 200,
            headers: { 'content-type': 'application/json' },
          }),
        )
    })
    vi.stubGlobal('fetch', vi.fn(() => pending))
    render(view())
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    expect(screen.queryByTestId('ma-status-card')).toBeNull()
    release()
    await screen.findByTestId('ma-status-card')
    expect(screen.queryByText('Loading…')).toBeNull()
  })

  it('shows the structured error with Retry, and Retry refetches and recovers', async () => {
    let fail = true
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        calls.push(String(input))
        const body = fail
          ? { error: { type: 'ma_unavailable', detail: 'connection refused' } }
          : CONNECTED
        return new Response(JSON.stringify(body), {
          status: fail ? 503 : 200,
          headers: { 'content-type': 'application/json' },
        })
      }),
    )
    render(view())

    const error = await screen.findByTestId('status-error')
    expect(error).toHaveTextContent('ma_unavailable')
    expect(error).toHaveTextContent('connection refused')
    expect(screen.queryByTestId('ma-status-card')).toBeNull()

    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    await screen.findByTestId('ma-status-card')
    expect(screen.queryByTestId('status-error')).toBeNull()
    expect(calls.every((url) => url === '/api/ma/status')).toBe(true)
  })
})
