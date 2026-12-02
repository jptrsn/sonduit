import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StatsView } from './StatsView'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import type { StatsHistoryRow, StatsSummary } from '../lib/types'

// Unit-05 build step 2 (vitest): the three top-lists + history render against
// fixture JSON; LinearProgress widths normalize to the LIST max (longest bar
// exactly 100%); the window selector refetches with the chosen `days`; an
// empty window shows the empty-state copy. MUI-internal note: for a
// determinate LinearProgress the width IS `value` — MUI renders it as
// aria-valuenow + translateX(value-100%) (node_modules/@mui/material/
// LinearProgress/LinearProgress.js), so pinning the rounded valuenow pins the
// normalized width without reaching into jsdom-uncomputed inline styles.

const SUMMARY: StatsSummary = {
  window_days: 30,
  plays: 12,
  skips: 2,
  top_artists: [
    { name: 'Daft Punk', plays: 8 },
    { name: 'M83', plays: 4 },
    { name: 'Justice', plays: 0 },
  ],
  top_albums: [
    { album: 'Random Access Memories', artist: 'Daft Punk', plays: 7 },
    { album: 'Discovery', artist: 'Daft Punk', plays: 7 },
  ],
  top_tracks: [
    { track_id: 7, title: 'Get Lucky', artist: 'Daft Punk', album: 'RAM', plays: 5 },
    { track_id: 9, title: 'Midnight City', artist: 'M83', album: 'HUD', plays: 3 },
  ],
}

const HISTORY: StatsHistoryRow[] = [
  {
    track_id: 9,
    title: 'Midnight City',
    artist: 'M83',
    album: 'Hurry Up, We’re Dreaming',
    kind: 'play',
    source: 'sync',
    occurred_at: '2026-12-02T11:00:00.000000Z',
  },
  {
    track_id: 7,
    title: 'Get Lucky',
    artist: null,
    album: null,
    kind: 'skip',
    source: 'subsonic',
    occurred_at: '2026-11-30T09:00:00.000000Z',
  },
]

const EMPTY_SUMMARY: StatsSummary = {
  window_days: 365,
  plays: 0,
  skips: 0,
  top_artists: [],
  top_albums: [],
  top_tracks: [],
}

function statsStub(bodies: { summary?: StatsSummary; history?: StatsHistoryRow[] }) {
  const summary = bodies.summary ?? SUMMARY
  const history = bodies.history ?? HISTORY
  return stubFetch((url): StubResponse => {
    if (url.includes('/api/stats/summary')) return { status: 200, body: summary }
    if (url.includes('/api/stats/history')) return { status: 200, body: history }
    return { status: 200, body: [] }
  })
}

function view() {
  return (
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <StatsView />
      </MemoryRouter>
    </ThemeProvider>
  )
}

// The frozen options, in contract order.
const OPTIONS = ['Last 7 days', 'Last 30 days', 'Last 90 days', 'Last 365 days']

async function chooseWindow(label: string): Promise<void> {
  await userEvent.click(screen.getByTestId('stats-window-selector'))
  const listbox = await screen.findByRole('listbox')
  await userEvent.click(within(listbox).getByRole('option', { name: label }))
  await waitFor(() => expect(screen.queryByRole('listbox')).toBeNull())
}

function progressValues(testId: string): (string | null)[] {
  return within(screen.getByTestId(testId))
    .getAllByRole('progressbar')
    .map((bar) => bar.getAttribute('aria-valuenow'))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('StatsView — criterion: the three top-lists + history render', () => {
  it('renders every list with name + count rows against the fixture JSON', async () => {
    const { calls } = statsStub({})
    render(view())

    // Exactly one summary fetch (default window 30) + one history fetch on
    // open. (The transient "Loading…" node is not asserted: with the stub
    // resolving synchronously it can paint and clear within one act() flush —
    // LibraryView.test pins it only under its fake-timer mode.)
    await screen.findByTestId('stats-top-artists')
    expect(calls.map((call) => call.url)).toEqual([
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
    ])

    const artists = screen.getByTestId('stats-top-artists')
    expect(within(artists).getByText('Daft Punk')).toBeInTheDocument()
    expect(within(artists).getByText('M83')).toBeInTheDocument()
    expect(within(artists).getByText('Justice')).toBeInTheDocument()
    expect(within(artists).getAllByTestId('stats-top-artists-count').map((el) => el.textContent)).toEqual([
      '8',
      '4',
      '0',
    ])

    const albums = screen.getByTestId('stats-top-albums')
    expect(within(albums).getByText('Random Access Memories')).toBeInTheDocument()
    expect(within(albums).getByText('Discovery')).toBeInTheDocument()
    // The artist renders as the album row's secondary; both fixture albums
    // share 'Daft Punk' there, so the ORDERED counts below are what pin the
    // row order (the name presences above only pin that each row rendered).
    expect(within(albums).getAllByText('Daft Punk')).toHaveLength(2)

    const tracks = screen.getByTestId('stats-top-tracks')
    expect(within(tracks).getByText('Get Lucky')).toBeInTheDocument()
    expect(within(tracks).getByText('Midnight City')).toBeInTheDocument()

    // The window line renders the SERVER's clamped window_days, not the request arg.
    expect(screen.getByTestId('stats-summary')).toHaveTextContent('30 days')
    expect(screen.getByTestId('stats-summary')).toHaveTextContent('12 plays, 2 skips')
  })

  it('a top-track row with neither artist nor album renders the em dash, like the history row (review round 1)', async () => {
    // One gap renders one way: both row kinds share secondaryLabel(), so the
    // data gap never collapses to '' on the tracks list while showing the
    // dash on history.
    statsStub({
      summary: {
        ...SUMMARY,
        top_tracks: [{ track_id: 12, title: 'Orphan', artist: null, album: null, plays: 2 }],
      },
    })
    render(view())
    const tracks = await screen.findByTestId('stats-top-tracks')
    const row = within(tracks).getByTestId('stats-top-tracks-row')
    expect(row).toHaveTextContent('Orphan')
    expect(row).toHaveTextContent('—')
  })

  it('history rows render title/artist + the relative-time formatter, in server order', async () => {
    statsStub({})
    render(view())
    const history = await screen.findByTestId('stats-history')
    const rows = within(history).getAllByTestId('stats-history-row')
    expect(rows).toHaveLength(2)
    // Order is the response order verbatim (occurred_at DESC server-side) —
    // newest first, no client re-sort.
    expect(rows[0]).toHaveTextContent('Midnight City')
    expect(rows[1]).toHaveTextContent('Get Lucky')
    const times = within(history).getAllByTestId('stats-history-time').map((el) => el.textContent)
    // Live clock against now(): the newest row is minutes-old (the fixture is
    // anchored at the 2026-12-02 harness date — relative arms pinned exactly
    // in format.test.ts; here only the arm ORDER is pinned).
    expect(times[0]).toMatch(/ago|just now$/)
    expect(times[1]).toMatch(/ago|just now$/)
    // Null artist/album renders the em dash data-gap, not blank.
    expect(rows[1]).toHaveTextContent('—')
  })
})

describe('StatsView — criterion: bar normalization (max = 100%)', () => {
  it('normalizes each list independently: longest exactly 100, ratios floor-round', async () => {
    statsStub({})
    render(view())
    await screen.findByTestId('stats-top-artists')

    // Artists max 8 → 100 / 50 / 0.
    expect(progressValues('stats-top-artists')).toEqual(['100', '50', '0'])
    // Albums are TIED (7, 7) — each bar is its own list's max, both 100. This
    // is what per-list (not cross-list) normalization must produce; a global
    // max across the three lists would render both at 70.
    expect(progressValues('stats-top-albums')).toEqual(['100', '100'])
    // Tracks max 5 → 100 / 60.
    expect(progressValues('stats-top-tracks')).toEqual(['100', '60'])
  })
})

describe('StatsView — criterion: window selector drives the refetch', () => {
  it('offers 7/30/90/365 and each choice refetches summary AND history with the chosen days', async () => {
    const { calls } = statsStub({})
    render(view())
    await screen.findByTestId('stats-top-artists')

    const selector = screen.getByTestId('stats-window-selector')
    await userEvent.click(selector)
    const listbox = await screen.findByRole('listbox')
    expect(within(listbox).getAllByRole('option').map((o) => o.textContent)).toEqual(OPTIONS)
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('listbox')).toBeNull())

    await chooseWindow('Last 90 days')
    await screen.findByTestId('stats-top-artists')
    const urls = () => calls.map((call) => call.url)
    expect(urls()).toEqual([
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
      '/api/stats/summary?days=90',
      '/api/stats/history?limit=50',
    ])
    // One pair of fetches per choice — no storm on option open/Escape.

    await chooseWindow('Last 7 days')
    await screen.findByTestId('stats-top-artists')
    expect(urls().slice(4)).toEqual([
      '/api/stats/summary?days=7',
      '/api/stats/history?limit=50',
    ])

    // The window is local state: no route change, no custom event bus.
    expect(calls.every((call) => call.init.method === undefined || call.init.method === 'GET')).toBe(true)
  })
})

describe('StatsView — criterion: empty window shows empty-state copy', () => {
  it('renders the empty-state copy instead of blank list containers', async () => {
    statsStub({ summary: EMPTY_SUMMARY, history: [] })
    render(view())
    const empty = await screen.findByTestId('stats-empty')
    expect(empty).toHaveTextContent('No listening activity in this window')
    // No list shells rendered (frozen: "empty-state copy", not empty boxes).
    expect(screen.queryByTestId('stats-top-artists')).toBeNull()
    expect(screen.queryByTestId('stats-top-albums')).toBeNull()
    expect(screen.queryByTestId('stats-top-tracks')).toBeNull()
    expect(screen.queryByTestId('stats-history')).toBeNull()
  })

  it('a partial window keeps content lists and shows history when present', async () => {
    statsStub({ summary: { ...EMPTY_SUMMARY, top_artists: [{ name: 'Solo', plays: 1 }] } })
    render(view())
    await screen.findByTestId('stats-top-artists')
    expect(screen.queryByTestId('stats-empty')).toBeNull()
    expect(screen.queryByTestId('stats-top-albums')).toBeNull()
    expect(screen.getByTestId('stats-history')).toBeInTheDocument()
  })

  it('no top-list rows but history present → history renders, NOT the empty copy', async () => {
    // The "nothing to list" condition is all-FOUR-empty: a user with recent
    // plays but zero rows inside the summary window (possible when skips
    // only ever fill the window… or any server-side window skew) must still
    // see their history.
    statsStub({ summary: EMPTY_SUMMARY, history: HISTORY })
    render(view())
    await screen.findByTestId('stats-history')
    expect(screen.queryByTestId('stats-empty')).toBeNull()
    expect(within(screen.getByTestId('stats-history')).getAllByTestId('stats-history-row')).toHaveLength(2)
  })

  it('renders the SERVER window_days on the summary line, not the request days (source pin)', async () => {
    // window_days === request days for every picker option (the backend
    // clamps 1–365 and the options are inside it), so no fetch fixture can
    // distinguish the two expressions — the clause is pinned as TEXT
    // instead (precedent: the frozen-clause text pins in the repo), because
    // swapping in `days` would silently lie about the window on any future
    // out-of-range entry.
    const source = (await import('./StatsView.tsx?raw')).default
    expect(source).toContain('summary.window_days')
    expect(source).not.toMatch(/\$\{days\} days/)
  })
})

describe('StatsView — error path', () => {
  it('a failed fetch renders an Alert whose Retry re-issues both fetches', async () => {
    const { calls } = stubFetch((_url, callIndex): StubResponse =>
      callIndex === 0
        ? { status: 500, body: { error: { type: 'db_error', detail: 'stats unreadable' } } }
        : _url.includes('/api/stats/summary')
          ? { status: 200, body: SUMMARY }
          : { status: 200, body: HISTORY },
    )
    render(view())
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('db_error')
    expect(alert).toHaveTextContent('stats unreadable')

    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await screen.findByTestId('stats-top-artists')
    expect(calls.map((call) => call.url)).toEqual([
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
    ])
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

describe('StatsView — refetch clears the old window (no stale rows under the new label)', () => {
  it('renders Loading… with the previous window gone while the chosen window is in flight, then the new data', async () => {
    // Deferred stub (the repo's stubFetch resolves synchronously, which can
    // hide a missing clear on load): each fetch parks until the test releases
    // it, so the in-between state is observable.
    interface Parked {
      url: string
      release: (response: StubResponse) => void
    }
    const parked: Parked[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (input: RequestInfo | URL) =>
          new Promise<Response>((resolve) => {
            parked.push({
              url: String(input),
              release: (response) =>
                resolve(
                  new Response(JSON.stringify(response.body), {
                    status: response.status,
                    headers: { 'content-type': 'application/json' },
                  }),
                ),
            })
          }),
      ),
    )
    render(view())

    // Mount pair: summary + history, parked then released.
    expect(parked.map((call) => call.url)).toEqual([
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
    ])
    await act(async () => {
      parked[0]?.release({ status: 200, body: SUMMARY })
      parked[1]?.release({ status: 200, body: HISTORY })
    })
    await screen.findByTestId('stats-top-artists')
    expect(screen.getByTestId('stats-summary')).toHaveTextContent('30 days')

    await chooseWindow('Last 90 days')
    expect(parked.map((call) => call.url)).toEqual([
      '/api/stats/summary?days=30',
      '/api/stats/history?limit=50',
      '/api/stats/summary?days=90',
      '/api/stats/history?limit=50',
    ])

    // In flight: the OLD window's rows and the old summary are gone and the
    // Loading line is back — a missing clear-on-load leaves the 30-day data
    // rendered here, which is exactly what this pins. (No re-render is
    // pending, so this is a synchronous check of the settled DOM.)
    expect(screen.queryByTestId('stats-top-artists')).toBeNull()
    expect(screen.queryByTestId('stats-top-albums')).toBeNull()
    expect(screen.queryByTestId('stats-top-tracks')).toBeNull()
    expect(screen.queryByTestId('stats-history')).toBeNull()
    expect(screen.queryByTestId('stats-summary')).toBeNull()
    expect(screen.getByText('Loading…')).toBeInTheDocument()

    await act(async () => {
      parked[2]?.release({ status: 200, body: { ...SUMMARY, window_days: 90 } })
      parked[3]?.release({ status: 200, body: HISTORY })
    })
    await screen.findByTestId('stats-top-artists')
    expect(screen.getByTestId('stats-summary')).toHaveTextContent('90 days')
    expect(screen.queryByText('Loading…')).toBeNull()
  })
})
