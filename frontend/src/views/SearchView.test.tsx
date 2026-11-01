import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement } from 'react'
import { SearchView } from './SearchView'
import { stubFetch } from '../test/fetch-stub'
import { ma503 } from '../test/fixtures'
import { fireResize, stubViewportRect } from '../test/virtual'
import type { SearchRow } from '../lib/types'

const ROW_HEIGHT = 56
const VIEWPORT_HEIGHT = 480

// Stubbed GET /api/search body — the flat combined SearchResult list the
// backend serves (backend/app/api/ma.py::search), US-02 journey data.
const artistRow: SearchRow = {
  media_type: 'artist',
  provider: 'spotify--s',
  item_id: 'artist-1',
  name: 'Daft Punk',
  uri: null,
  artwork_url: 'http://127.0.0.1:12291/imageproxy/artist-1',
  artist: null,
  album: null,
  duration: null,
  mb_track_id: null,
  mb_album_id: null,
  mb_artist_id: null,
}
const albumRow: SearchRow = {
  ...artistRow,
  media_type: 'album',
  item_id: 'album-1',
  name: 'Random Access Memories',
  artwork_url: null,
  artist: 'Daft Punk',
  album: 'Random Access Memories',
}
const trackRow: SearchRow = {
  ...albumRow,
  media_type: 'track',
  item_id: 'track-1',
  name: 'Get Lucky',
  duration: 369,
}
const searchResults: SearchRow[] = [artistRow, albumRow, trackRow]

// Mirrors src/main.tsx (ThemeProvider) + a router context, per the unit's
// test convention.
function view(query: string): ReactElement {
  return (
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <SearchView query={query} />
      </MemoryRouter>
    </ThemeProvider>
  )
}

// Advance the debounce clock and flush the fetch stub's promise chain.
async function runTimers(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
    for (let i = 0; i < 20; i++) {
      await Promise.resolve()
    }
  })
}

function primeResults(count: number): void {
  const scroller = screen.getByTestId('virtual-scroll')
  stubViewportRect(scroller, VIEWPORT_HEIGHT, count * ROW_HEIGHT)
  fireResize()
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

// Unit spec, criterion 11: "<2 chars → no fetch; typing 'Da' (≥2) after
// 300 ms debounces to exactly one GET /api/search?q=Da-shaped fetch;
// results render the stubbed SearchRows; clearing the field returns to the
// previous view without a fetch (tests)."
describe('SearchView — criterion 11: debounce', () => {
  it('does not fetch for a <2-char query, even after the debounce window passes', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))
    render(view('D'))
    await runTimers(1000)
    expect(calls).toHaveLength(0)
    expect(screen.getByText('Type at least 2 characters to search')).toBeInTheDocument()
  })

  it('treats whitespace-only as <2 chars: no fetch', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))
    render(view('   '))
    await runTimers(1000)
    expect(calls).toHaveLength(0)
    expect(screen.getByText('Type at least 2 characters to search')).toBeInTheDocument()
  })

  it('fetches exactly once, after 300 ms, for "Da"', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))
    render(view('Da'))
    expect(calls).toHaveLength(0)
    await runTimers(299)
    expect(calls).toHaveLength(0)
    await runTimers(1)
    expect(calls).toHaveLength(1)
    expect(calls[0].url).toBe('/api/search?q=Da')
  })

  it('coalesces successive keystrokes inside the window to ONE fetch (Da→Daf→Daft)', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))
    const { rerender } = render(view('Da'))
    await runTimers(100)
    rerender(view('Daf'))
    await runTimers(100)
    rerender(view('Daft'))
    await runTimers(300)
    expect(calls).toHaveLength(1)
    expect(calls[0].url).toBe('/api/search?q=Daft')
  })

  it('URL-encodes the query', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))
    render(view('Da ft'))
    await runTimers(300)
    expect(calls).toHaveLength(1)
    expect(calls[0].url).toBe('/api/search?q=Da%20ft')
  })
})

describe('SearchView — criterion 11: results render', () => {
  it('renders the stubbed SearchRows through the D4 Search adapter', async () => {
    stubFetch(() => ({ status: 200, body: searchResults }))
    render(view('Daft'))
    await runTimers(300)
    primeResults(searchResults.length)

    const artist = screen.getByText('Daft Punk').closest('tr') as HTMLElement
    expect(within(artist).getByText('artist')).toBeInTheDocument()
    expect(within(artist).getByText('spotify--s')).toBeInTheDocument()
    // null artist + null album → both the artist/album cell and the
    // duration cell are em dashes.
    expect(within(artist).getAllByText('—')).toHaveLength(2)
    const img = within(artist).getByTestId('artwork-img')
    expect(img).toHaveAttribute('src', artistRow.artwork_url)
    expect(img).toHaveAttribute('alt', 'Daft Punk')

    const album = screen.getByText('Random Access Memories').closest('tr') as HTMLElement
    expect(within(album).getByText('album')).toBeInTheDocument()
    expect(within(album).getByText('Daft Punk — Random Access Memories')).toBeInTheDocument()
    expect(within(album).getByTestId('artwork-placeholder')).toBeInTheDocument()

    const track = screen.getByText('Get Lucky').closest('tr') as HTMLElement
    expect(within(track).getByText('track')).toBeInTheDocument()
    expect(within(track).getByText('Daft Punk — Random Access Memories')).toBeInTheDocument()
    expect(within(track).getByText('spotify--s')).toBeInTheDocument()
    expect(within(track).getByText('6:09')).toBeInTheDocument()
    expect(within(track).getByTestId('artwork-placeholder')).toBeInTheDocument()
  })

  it('shows the table empty state for an empty result set', async () => {
    stubFetch(() => ({ status: 200, body: [] }))
    render(view('zz'))
    await runTimers(300)
    expect(screen.getByText('No rows to display')).toBeInTheDocument()
  })
})

describe('SearchView — criterion 11: clearing', () => {
  it('clearing to "" performs no new fetch; the same query never refetches', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: searchResults }))
    const { rerender } = render(view('Daft'))
    await runTimers(300)
    expect(calls).toHaveLength(1)

    // Same query prop, parent re-render: previously fetched results do not
    // trigger a refetch.
    rerender(view('Daft'))
    await runTimers(1000)
    expect(calls).toHaveLength(1)

    // Clear: hint branch renders, no timer was ever armed for it.
    rerender(view(''))
    expect(screen.getByText('Type at least 2 characters to search')).toBeInTheDocument()
    await runTimers(1000)
    expect(calls).toHaveLength(1)
  })
})

describe('SearchView — criterion 11/12: MA-down and error states', () => {
  it('a 503 ma_unavailable renders an Alert with a Retry that re-issues the fetch', async () => {
    const { calls } = stubFetch((_url, callIndex) =>
      callIndex === 0 ? { status: 503, body: ma503 } : { status: 200, body: searchResults },
    )
    render(view('Da'))
    await runTimers(300)
    expect(calls).toHaveLength(1)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('ma_unavailable')
    fireEvent.click(within(alert).getByRole('button', { name: /retry/i }))
    await runTimers(0)

    expect(calls).toHaveLength(2)
    expect(calls[1].url).toBe('/api/search?q=Da')
    expect(screen.queryByRole('alert')).toBeNull()
    primeResults(searchResults.length)
    expect(screen.getByText('Get Lucky')).toBeInTheDocument()
  })

  it('a non-MA error names its type and offers no Retry', async () => {
    stubFetch(() => ({
      status: 404,
      body: { error: { type: 'provider_disabled', detail: 'provider out of scope' } },
    }))
    render(view('Da'))
    await runTimers(300)
    expect(screen.getByRole('alert')).toHaveTextContent('provider_disabled')
    expect(screen.queryByRole('button', { name: /retry/i })).toBeNull()
  })
})

// Unit-04 criterion 1 (PR #22 round 1, orchestrator ruling: wire it):
// Search-track rows carry the three-action D6 menu — the two frozen D6
// originals plus "Play on…" — while non-track results open nothing (the
// payloadFromSearchRow null → no-menu rule, browse parity). "Play on…"
// uses the D2 provider+item_id selector: search candidates are un-indexed,
// there is no tracks-table id to send.
const PICKER_PLAYERS = [
  { player_id: 'kitchen-speaker', name: 'Kitchen', available: true, powered: true },
  { player_id: 'bedroom-speaker', name: 'Bedroom', available: false, powered: false },
]
const PLAY_BODY = {
  selector: 'provider_item',
  playlist: null,
  generated_at: '2026-10-27T14:13:37.261359Z',
  items: [],
  queue: { queue_id: 'q-1', state: 'playing', current_index: 0 },
}

function stubSearchAndPlay() {
  const { calls } = stubFetch((url, callIndex) => {
    const method = calls[callIndex]?.init.method ?? 'GET'
    if (url.startsWith('/api/search')) {
      return { status: 200, body: searchResults }
    }
    if (url === '/api/players' && method === 'GET') {
      return { status: 200, body: PICKER_PLAYERS }
    }
    if (url === '/api/playback-plan/play' && method === 'POST') {
      return { status: 200, body: PLAY_BODY }
    }
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  const postTo = (url: string) =>
    calls.filter((call) => call.url === url && call.init.method === 'POST')
  return { calls, postTo }
}

describe('SearchView — unit-04 criterion 1: search-track context menu', () => {
  // The menu/picker flows are userEvent + MUI-transition driven (the
  // TrackContextMenu.test convention) — the debounce fake-timer harness
  // above stays intact for every other case here.
  beforeEach(() => {
    vi.useRealTimers()
  })

  async function primeResultsFromFetch(): Promise<void> {
    render(view('Daft'))
    await screen.findByTestId('virtual-scroll')
    primeResults(searchResults.length)
    await screen.findByText('Get Lucky')
  }

  it('right-clicking a search-TRACK row opens the three-item menu (both D6 originals + "Play on…")', async () => {
    stubSearchAndPlay()
    await primeResultsFromFetch()
    fireEvent.contextMenu(screen.getByText('Get Lucky').closest('tr') as HTMLElement)
    const menu = await screen.findByRole('menu')
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'New playlist with this track',
      'Add to playlist…',
      'Play on…',
    ])
  })

  it('right-clicking a NON-track result (artist row) opens no menu', async () => {
    stubSearchAndPlay()
    await primeResultsFromFetch()
    fireEvent.contextMenu(screen.getByText('Daft Punk').closest('tr') as HTMLElement)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('"Play on…" → picker → Kitchen → EXACTLY ONE POST {player_id, provider, item_id}, never track_id', async () => {
    const { postTo } = stubSearchAndPlay()
    await primeResultsFromFetch()
    fireEvent.contextMenu(screen.getByText('Get Lucky').closest('tr') as HTMLElement)
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Play on…' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Kitchen' }))
    await waitFor(() => expect(postTo('/api/playback-plan/play')).toHaveLength(1))
    const body = JSON.parse(String(postTo('/api/playback-plan/play')[0]?.init.body)) as Record<
      string,
      unknown
    >
    expect(body).toEqual({
      player_id: 'kitchen-speaker',
      provider: 'spotify--s',
      item_id: 'track-1',
    })
    expect(body).not.toHaveProperty('track_id')
  })
})
