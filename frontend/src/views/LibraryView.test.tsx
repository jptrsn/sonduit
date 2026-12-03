import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter } from 'react-router-dom'
import { LibraryView } from './LibraryView'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { fireResize, fireScroll, stubViewportRect } from '../test/virtual'
import type { TrackRow } from '../lib/types'

// Unit-05 step 2, criterion 3 (vitest half): GET /api/tracks pages of 200
// appended via VirtualTable.onApproachBottom, "N of M" header, the loop
// stopping at rows.length >= total, and the 300 ms-debounced server-side q
// resetting the page cursor with a fresh total. Row shapes are the frozen
// TrackRow (backend/app/api/tracks.py TrackOut).

const ROW_HEIGHT = 56
const VIEWPORT_HEIGHT = 480
const DATE_ADDED = '2026-01-15T10:00:00+00:00'

function trackRow(n: number, overrides: Partial<TrackRow> = {}): TrackRow {
  return {
    id: n,
    provider: 'local--1',
    provider_item_id: `seed-${n}`,
    title: `Track ${n}`,
    artist: null,
    album: null,
    duration: 60 + n,
    artwork_url: null,
    play_count: 0,
    skip_count: 0,
    rating: 0,
    date_added: DATE_ADDED,
    last_played: null,
    last_skipped: null,
    ...overrides,
  }
}

// The 250-row catalog stub (criterion 3's "a 250-row stub → 2 fetches").
// Track 1 carries rating 70 → 3.5 stars (the frozen mapping, unit-05 step 1).
const ALL: TrackRow[] = Array.from({ length: 250 }, (_, index) =>
  trackRow(index + 1, index === 0 ? { rating: 70 } : {}),
)

function respondLibrary(url: string): StubResponse {
  const params = new URL(url, 'http://localhost/').searchParams
  const limit = Number(params.get('limit'))
  const offset = Number(params.get('offset'))
  const q = params.get('q')
  const all = q === null ? ALL : ALL.filter((row) => row.title.includes(q))
  return { status: 200, body: { items: all.slice(offset, offset + limit), total: all.length } }
}

function view() {
  return (
    <ThemeProvider theme={createTheme()}>
      {/* MemoryRouter (unit-05 step 5): the wired-in TrackContextMenu uses
          useNavigate for the instant-create "Open" offer. */}
      <MemoryRouter>
        <LibraryView />
      </MemoryRouter>
    </ThemeProvider>
  )
}

// Advance the (fake) debounce clock and flush the fetch stub's promise chain.
async function runTimers(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
    for (let i = 0; i < 20; i++) {
      await Promise.resolve()
    }
  })
}

// jsdom has no layout: the virtualizer renders no window until the scroll
// element reports a viewport (src/test/virtual.tsx) — the makeRowsVisible
// pattern from src/App.test.tsx, synchronous under fake timers (RTL's
// findBy* polls on timers the fake clock never advances, the convention
// SearchView.test established for this file's timer mode).
function makeRowsVisible(scrollHeight: number): HTMLElement {
  const el = screen.getByTestId('virtual-scroll')
  stubViewportRect(el, VIEWPORT_HEIGHT, scrollHeight)
  fireResize()
  return el
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('LibraryView — criterion 3: incremental pages + total', () => {
  it('issues exactly one page-0 fetch, appends offset=200 on approach, stops at total', async () => {
    const { calls } = stubFetch(respondLibrary)
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))

    render(view())
    expect(screen.getByText('Loading…')).toBeInTheDocument()
    await runTimers(0)

    // Initial render: EXACTLY one fetch, the pinned page-0 URL.
    expect(tracks()).toHaveLength(1)
    expect(tracks()[0]?.url).toBe('/api/tracks?limit=200&offset=0')
    expect(screen.getByText('200 of 250')).toBeInTheDocument()

    // A primed viewport at the top is not near the bottom: no spurious fetch.
    const scroller = makeRowsVisible(200 * ROW_HEIGHT)
    expect(tracks()).toHaveLength(1)

    // Scroll near the bottom (rows.length < total) → the second page.
    fireScroll(scroller, 200 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    expect(tracks()).toHaveLength(2)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=200')
    await runTimers(0)
    expect(screen.getByText('250 of 250')).toBeInTheDocument()

    // Back to the (new) bottom: rows.length >= total → NO third fetch.
    stubViewportRect(scroller, VIEWPORT_HEIGHT, 250 * ROW_HEIGHT)
    fireScroll(scroller, 250 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    await runTimers(0)
    expect(tracks()).toHaveLength(2)
  })

  it('dedupes appended rows by id when a server-side window shift re-serves a boundary row (invariant 28 paging)', async () => {
    // A lazy insertion mid-paging (instant-create indexes a row into the
    // DESC list) shifts the offset window: the offset=200 response can
    // re-serve the row the client already has at index 199. Without the
    // append dedupe, rows.length would OVERCOUNT (header "251 of 250").
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        const page2 = url.includes('offset=200')
        const items = page2 ? [ALL[199] as TrackRow, ...ALL.slice(200, 249)] : ALL.slice(0, 200)
        return new Response(JSON.stringify({ items, total: 250 }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        })
      }),
    )
    render(view())
    await runTimers(0)
    const scroller = makeRowsVisible(200 * ROW_HEIGHT)
    fireScroll(scroller, 200 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    await runTimers(0)
    expect(screen.getByText('249 of 250')).toBeInTheDocument()
  })

  it('a debounced search resets the cursor: one fetch with q and offset=0, total refreshes', async () => {
    const { calls } = stubFetch(respondLibrary)
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))

    render(view())
    await runTimers(0)
    expect(tracks()).toHaveLength(1)
    expect(screen.getByText('200 of 250')).toBeInTheDocument()

    fireEvent.change(screen.getByRole('textbox', { name: 'library search' }), {
      target: { value: 'Track 1' },
    })
    await runTimers(299)
    expect(tracks()).toHaveLength(1) // still inside the debounce window
    await runTimers(1)
    // Exactly one new fetch: page 0 of the server-side q.
    expect(tracks()).toHaveLength(2)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=0&q=Track%201')
    await runTimers(0)

    // Total refreshed from the response: 'Track 1' matches Track 1, Track
    // 10–19, Track 100–199 → 111 rows, REPLACING the previous 200.
    expect(screen.getByText('111 of 111')).toBeInTheDocument()
    makeRowsVisible(111 * ROW_HEIGHT)
    expect(screen.getByText('Track 1', { exact: true })).toBeInTheDocument()
  })
})

describe('LibraryView — criterion 3: the TrackRow adapter columns', () => {
  it('renders RatingStars at 3.5 for rating 70, and the Intl-formatted date_added + em-dash last_played', async () => {
    stubFetch(respondLibrary)
    render(view())
    await runTimers(0)
    makeRowsVisible(200 * ROW_HEIGHT)

    const row = screen.getByText('Track 1', { exact: true }).closest('tr') as HTMLElement
    // Interactive stars: the checked radio carries the 0–5 value (3.5 for
    // rating 70 — the frozen mapping pinned in RatingStars.test).
    const checked = within(row)
      .getAllByRole('radio')
      .filter((radio) => (radio as HTMLInputElement).checked)
      .map((radio) => (radio as HTMLInputElement).value)
    expect(checked).toEqual(['3.5'])

    expect(within(row).getByText(new Intl.DateTimeFormat().format(new Date(DATE_ADDED)))).toBeInTheDocument()
    // null last_played → em dash (the duration cell shows 1:01, not a dash).
    expect(within(row).getByText('—')).toBeInTheDocument()
    expect(within(row).getByText('1:01')).toBeInTheDocument()
  })
})

describe('LibraryView — D6 context menu (unit-05 step 5)', () => {
  it('the "row actions" IconButton opens the D6 menu with both actions', async () => {
    stubFetch(respondLibrary)
    render(view())
    await runTimers(0)
    makeRowsVisible(200 * ROW_HEIGHT)

    const row = screen.getByText('Track 1', { exact: true }).closest('tr') as HTMLElement
    fireEvent.click(within(row).getByRole('button', { name: 'row actions' }))
    await runTimers(0)
    const menu = screen.getByRole('menu')
    expect(
      within(menu).getByRole('menuitem', { name: 'New playlist with this track' }),
    ).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
  })

  it('right-clicking a row opens the same menu', async () => {
    stubFetch(respondLibrary)
    render(view())
    await runTimers(0)
    makeRowsVisible(200 * ROW_HEIGHT)

    const row = screen.getByText('Track 1', { exact: true }).closest('tr') as HTMLElement
    fireEvent.contextMenu(row)
    await runTimers(0)
    const menu = screen.getByRole('menu')
    expect(
      within(menu).getByRole('menuitem', { name: 'New playlist with this track' }),
    ).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
  })
})

describe('LibraryView — error and empty states', () => {
  it('a failed fetch renders an Alert whose Retry re-issues the page-0 fetch', async () => {
    const { calls } = stubFetch((_url, callIndex) =>
      callIndex === 0
        ? { status: 500, body: { error: { type: 'db_error', detail: 'catalog unreadable' } } }
        : respondLibrary(_url),
    )
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))

    render(view())
    await runTimers(0)
    expect(tracks()).toHaveLength(1)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('db_error')
    expect(alert).toHaveTextContent('catalog unreadable')

    fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await runTimers(0)
    // Retry re-issued EXACTLY the page-0 fetch — and the success now renders.
    expect(tracks()).toHaveLength(2)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=0')
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByText('200 of 250')).toBeInTheDocument()
  })

  it('an empty catalog falls through to the table empty state', async () => {
    stubFetch(() => ({ status: 200, body: { items: [], total: 0 } }))
    render(view())
    await runTimers(0)
    expect(screen.getByText('0 of 0')).toBeInTheDocument()
    expect(screen.getByText('No rows to display')).toBeInTheDocument()
  })
})

// ---------------------------------------------------------------------------
// U6 (multi-user-ui-stats unit 06, unit-06 step 2): the toolbar. Appended to
// this file rather than branched — the criterion-3/d6/error pins above stay
// byte-for-byte UNMODIFIED (the frozen "existing pins UNMODIFIED" rule), and the
// new describe blocks below are the extension the unit spec names: the draw
// renders rows + Clear restores, and the sort control emits `sort=affinity`.
// ---------------------------------------------------------------------------

// A draw response: SurpriseItemOut rows = TrackOut + score (app/api/surprise.py).
function surpriseItem(n: number): TrackRow & { score: number } {
  return { ...trackRow(n, { title: `Surprise ${n}` }), score: 0.75 - n / 100 }
}

const DRAW = Array.from({ length: 10 }, (_, index) => surpriseItem(index + 1))

// respondLibrary above answers /api/tracks; this adds the surprise route so one
// stub serves both surfaces. The seed the button sent is recorded for the
// passthrough claim.
function respondLibraryAndSurprise(url: string): StubResponse {
  if (url.includes('/api/library/surprise')) {
    return { status: 200, body: { items: DRAW, seed: 42 } }
  }
  return respondLibrary(url)
}

function viewAt(route: string) {
  return (
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter initialEntries={[route]}>
        <LibraryView />
      </MemoryRouter>
    </ThemeProvider>
  )
}

describe('LibraryView — U6 toolbar: Surprise me (criterion 3)', () => {
  it('the button draws through the same table, and Clear restores the library', async () => {
    const { calls } = stubFetch(respondLibraryAndSurprise)
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))
    const draws = () => calls.filter((call) => call.url.includes('/api/library/surprise'))

    render(viewAt('/library'))
    await runTimers(0)
    // The library is on screen first (the toolbar does not suppress it).
    expect(screen.getByText('200 of 250')).toBeInTheDocument()
    expect(draws()).toHaveLength(0) // no draw until asked (zero writes, zero cost)

    fireEvent.click(screen.getByTestId('surprise-me-button'))
    await runTimers(0)
    // Exactly one draw, the contract's limit=10, and NO seed (the URL pinned none).
    expect(draws()).toHaveLength(1)
    expect(draws()[0]?.url).toBe('/api/library/surprise?limit=10')
    // Clicking again while the draw is in flight does not stack requests.
    expect(draws()).toHaveLength(1)

    // The draw renders through the SAME VirtualTable columns: a drawn row's title
    // cell is the D4 adapter's name cell, and the count line says surprise.
    // (jsdom has no layout, so the virtualizer needs a primed viewport.)
    expect(screen.getByTestId('surprise-count')).toHaveTextContent('10 surprises')
    makeRowsVisible(DRAW.length * ROW_HEIGHT)
    expect(screen.getByText('Surprise 1', { exact: true })).toBeInTheDocument()
    // The library's "N of M" line is gone — the table shows the draw, not the catalog.
    expect(screen.queryByText('200 of 250')).toBeNull()

    // Clear restores the library. The rows re-fetch (the draw never touched
    // `rows`, and returning means showing what the catalog says now).
    fireEvent.click(screen.getByTestId('surprise-clear-button'))
    await runTimers(0)
    expect(screen.getByText('200 of 250')).toBeInTheDocument()
    expect(screen.queryByTestId('surprise-count')).toBeNull()
    expect(tracks()).toHaveLength(2)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=0')
    expect(draws()).toHaveLength(1) // Clear never re-draws
  })

  it('a drawn row opens the UNCHANGED context menu through the row-actions trigger', async () => {
    // The reuse proof: TrackContextMenu gets no new props and a drawn row is a
    // TrackOut row, so the D6 menu (all three actions) opens exactly as it does
    // for a library row.
    stubFetch(respondLibraryAndSurprise)
    render(viewAt('/library'))
    await runTimers(0)
    fireEvent.click(screen.getByTestId('surprise-me-button'))
    await runTimers(0)
    makeRowsVisible(DRAW.length * ROW_HEIGHT)

    const row = screen.getByText('Surprise 1', { exact: true }).closest('tr') as HTMLElement
    fireEvent.click(within(row).getByRole('button', { name: 'row actions' }))
    await runTimers(0)
    const menu = screen.getByRole('menu')
    expect(
      within(menu).getByRole('menuitem', { name: 'New playlist with this track' }),
    ).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Play on…' })).toBeInTheDocument()
  })

  it('forwards the documented ?seed= passthrough from the hash route query', async () => {
    const { calls } = stubFetch(respondLibraryAndSurprise)
    render(viewAt('/library?seed=42'))
    await runTimers(0)
    fireEvent.click(screen.getByTestId('surprise-me-button'))
    await runTimers(0)
    const draw = calls.find((call) => call.url.includes('/api/library/surprise'))
    expect(draw?.url).toBe('/api/library/surprise?limit=10&seed=42')
  })

  it('ignores a non-integer seed rather than sending a request the server would 422', async () => {
    const { calls } = stubFetch(respondLibraryAndSurprise)
    render(viewAt('/library?seed=abc'))
    await runTimers(0)
    fireEvent.click(screen.getByTestId('surprise-me-button'))
    await runTimers(0)
    const draw = calls.find((call) => call.url.includes('/api/library/surprise'))
    expect(draw?.url).toBe('/api/library/surprise?limit=10')
  })

  it('a failed draw shows an Alert with Retry and leaves the library state intact', async () => {
    const { calls } = stubFetch((url) =>
      url.includes('/api/library/surprise')
        ? { status: 500, body: { error: { type: 'db_error', detail: 'history unreadable' } } }
        : respondLibraryAndSurprise(url),
    )
    render(viewAt('/library'))
    await runTimers(0)
    fireEvent.click(screen.getByTestId('surprise-me-button'))
    await runTimers(0)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('db_error')
    expect(alert).toHaveTextContent('history unreadable')
    // Clear is still available: a failed draw must not strand the viewer.
    fireEvent.click(screen.getByTestId('surprise-clear-button'))
    await runTimers(0)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByText('200 of 250')).toBeInTheDocument()
    // Returning to the library re-runs its page-0 fetch: the draw never touched
    // `rows`, so the catalog is re-read rather than trusted from before the draw.
    expect(
      calls
        .filter((call) => call.url.startsWith('/api/tracks'))
        .map((call) => call.url),
    ).toEqual(['/api/tracks?limit=200&offset=0', '/api/tracks?limit=200&offset=0'])
  })
})

describe('LibraryView — U6 toolbar: the sort control (criterion 2, client half)', () => {
  it('choosing Affinity re-fetches page 0 with sort=affinity and pages with it too', async () => {
    const { calls } = stubFetch(respondLibrary)
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))

    render(viewAt('/library'))
    await runTimers(0)
    // The default arm sends NO sort parameter at all (byte-identical to U5).
    expect(tracks()[0]?.url).toBe('/api/tracks?limit=200&offset=0')

    // MUI Select opens on mousedown (StatsView.test uses userEvent, which needs
    // the real clock; this file runs fake timers for the debounce, so drive the
    // two DOM events the Select actually listens to).
    fireEvent.mouseDown(screen.getByTestId('library-sort-control'))
    await runTimers(50)
    const listbox = screen.getByRole('listbox')
    fireEvent.click(within(listbox).getByRole('option', { name: 'Affinity' }))
    await runTimers(50)

    // Exactly one new fetch: page 0 of the affinity order.
    expect(tracks()).toHaveLength(2)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=0&sort=affinity')

    // Paging carries the same sort, so a page is a slice of one order.
    const scroller = makeRowsVisible(200 * ROW_HEIGHT)
    fireScroll(scroller, 200 * ROW_HEIGHT - VIEWPORT_HEIGHT)
    await runTimers(0)
    expect(tracks()).toHaveLength(3)
    expect(tracks()[2]?.url).toBe('/api/tracks?limit=200&offset=200&sort=affinity')
  })

  it('the default arm keeps sending no sort parameter after a search, too', async () => {
    const { calls } = stubFetch(respondLibrary)
    const tracks = () => calls.filter((call) => call.url.startsWith('/api/tracks'))
    render(viewAt('/library'))
    await runTimers(0)
    fireEvent.change(screen.getByRole('textbox', { name: 'library search' }), {
      target: { value: 'Track 1' },
    })
    await runTimers(300)
    expect(tracks()[1]?.url).toBe('/api/tracks?limit=200&offset=0&q=Track%201')
    expect(tracks()[1]?.url).not.toContain('sort')
  })
})

describe('readSurpriseSeed — the documented passthrough', () => {
  it('reads an integer from either query position and ignores anything else', async () => {
    const { readSurpriseSeed } = await import('./LibraryView')
    expect(readSurpriseSeed('seed=42', '')).toBe(42)
    expect(readSurpriseSeed('', 'seed=42')).toBe(42)
    expect(readSurpriseSeed('seed=0', '')).toBe(0) // 0 is a seed, not "absent"
    expect(readSurpriseSeed('seed=-7', '')).toBe(-7)
    expect(readSurpriseSeed('', '')).toBeUndefined()
    expect(readSurpriseSeed('seed=abc', '')).toBeUndefined()
    expect(readSurpriseSeed('seed=4.5', 'limit=10')).toBeUndefined()
    // The route query wins when both carry one, and a blank route value falls
    // through to the document query.
    expect(readSurpriseSeed('seed=1', 'seed=2')).toBe(1)
    expect(readSurpriseSeed('seed=', 'seed=2')).toBe(2)
  })
})
