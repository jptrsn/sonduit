import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen } from '@testing-library/react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { WhoamiChip, whoamiLabel } from './WhoamiChip'
import { stubFetch } from '../test/fetch-stub'
import type { Whoami } from '../lib/types'

// Intent 9 U6 (unit-06 step 2): the header chip renders each identity arm from a
// fetch-mocked GET /api/whoami. The three arms are the frozen contract's —
// display_name, else user_id, else "Sonduit" when is_default — and the fourth is
// the failure arm, which renders NOTHING: "Sonduit" is the single-user label, so
// a fabricated fallback would tell a multi-user household it is the default user.
//
// The companion pins: the chip reads whoami exactly ONCE per mount (the frozen
// "reads whoami once per load") and the invariant-25 identity-header extension
// lives in src/lib/api.test.ts, where the fetch init is captured.

function whoami(overrides: Partial<Whoami>): Whoami {
  return { user_id: 'default', display_name: null, is_default: true, ...overrides }
}

function chip() {
  return (
    <ThemeProvider theme={createTheme()}>
      <WhoamiChip />
    </ThemeProvider>
  )
}

// Flush the stub's promise chain without a timer (no fake timers needed: the chip
// has no debounce, and RTL's findBy* would poll a clock that runs normally here).
async function settle(): Promise<void> {
  await act(async () => {
    for (let i = 0; i < 20; i++) {
      await Promise.resolve()
    }
  })
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('whoamiLabel — the frozen three-arm rule', () => {
  it('prefers the proxy display name, falls back to the id, then to Sonduit', () => {
    expect(whoamiLabel(whoami({ display_name: 'Marlene', is_default: false, user_id: 'ha-1' }))).toBe(
      'Marlene',
    )
    expect(whoamiLabel(whoami({ display_name: null, is_default: false, user_id: 'ha-1' }))).toBe(
      'ha-1',
    )
    // is_default: the id is the literal "default", which is not a name.
    expect(whoamiLabel(whoami({ display_name: null, is_default: true }))).toBe('Sonduit')
    // A non-default user whose id happens to be "default" still shows the id — the
    // label rule keys on is_default, exactly as the contract states.
    expect(whoamiLabel(whoami({ display_name: null, is_default: false, user_id: 'default' }))).toBe(
      'default',
    )
  })
})

describe('WhoamiChip — each identity arm (fetch-mocked)', () => {
  it('renders the proxy display name and reads whoami exactly once per load', async () => {
    const { calls } = stubFetch((url) =>
      url.includes('/api/whoami')
        ? { status: 200, body: whoami({ user_id: 'ha-1', display_name: 'Marlene', is_default: false }) }
        : { status: 200, body: [] },
    )
    render(chip())
    const chipEl = await screen.findByTestId('whoami-chip')
    expect(chipEl).toHaveTextContent('Marlene')
    // Once per load (frozen contract): no poll, no second request.
    expect(calls.filter((call) => call.url.includes('/api/whoami'))).toHaveLength(1)
  })

  it('renders the user id when the proxy sent no display name', async () => {
    stubFetch((url) =>
      url.includes('/api/whoami')
        ? { status: 200, body: whoami({ user_id: '01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13', display_name: null, is_default: false }) }
        : { status: 200, body: [] },
    )
    render(chip())
    await settle()
    expect(screen.getByTestId('whoami-chip')).toHaveTextContent(
      '01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13',
    )
  })

  it('renders Sonduit for the default user', async () => {
    stubFetch((url) =>
      url.includes('/api/whoami')
        ? { status: 200, body: whoami({ user_id: 'default', display_name: null, is_default: true }) }
        : { status: 200, body: [] },
    )
    render(chip())
    await settle()
    expect(screen.getByTestId('whoami-chip')).toHaveTextContent('Sonduit')
  })
})

describe('WhoamiChip — the failure arm', () => {
  it('renders nothing when whoami fails, rather than the single-user label', async () => {
    // The misattribution guard: "Sonduit" is what a default-user install shows, so
    // on a 500 the chip must be ABSENT — present-and-wrong is worse than absent.
    stubFetch((url) =>
      url.includes('/api/whoami')
        ? { status: 500, body: { error: { type: 'db_error', detail: 'unreadable' } } }
        : { status: 200, body: [] },
    )
    render(chip())
    await settle()
    expect(screen.queryByTestId('whoami-chip')).toBeNull()
  })
})
