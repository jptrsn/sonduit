import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { RouterProvider } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createAppRouter } from './router'
import { stubFetch } from './test/fetch-stub'
import { playlistsList, providersList } from './test/fixtures'
import { fireResize, stubViewportRect } from './test/virtual'
import type { BrowseRow, SearchRow } from './lib/types'

// Unit-05 step 3: the drawer's Smart/Static LINK sections are replaced by
// the PlaylistsDrawer — the nav keeps only the Library link, the playlist
// sections are headings + per-section New buttons (asserted separately).
const APP_FETCH_DEFAULTS = (url: string) =>
  url.endsWith('/api/playlists')
    ? { status: 200 as const, body: playlistsList }
    : url.startsWith('/api/tracks')
      ? { status: 200 as const, body: { items: [], total: 0 } }
      : { status: 200 as const, body: [] }

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.location.hash = ''
})

// Mirrors src/main.tsx: ThemeProvider (default theme) + hash router.
function renderApp() {
  return render(
    <ThemeProvider theme={createTheme()}>
      <RouterProvider router={createAppRouter()} />
    </ThemeProvider>,
  )
}

function browseRow(overrides: Partial<BrowseRow>): BrowseRow {
  return {
    item_id: 'x',
    provider: 'local--1',
    name: 'x',
    media_type: 'folder',
    is_folder: true,
    path: null,
    uri: null,
    artwork_url: null,
    title: null,
    artist: null,
    album: null,
    duration: null,
    track: null,
    ...overrides,
  }
}

const LOCAL_TOP: BrowseRow[] = [
  browseRow({ item_id: 'root', name: '..', path: 'root' }),
  browseRow({ item_id: 'Music', name: 'Music', path: 'local--1://Music' }),
  browseRow({
    item_id: 'f-2',
    name: 'No Metadata',
    media_type: 'track',
    is_folder: false,
    title: 'No Metadata',
    duration: 0,
  }),
]

const LOCAL_MUSIC: BrowseRow[] = [
  browseRow({ item_id: 'back', name: '..', path: 'local--1://' }),
  browseRow({
    item_id: 'f-1',
    name: 'Midnight City',
    media_type: 'track',
    is_folder: false,
    title: 'Midnight City',
    artist: 'M83',
    album: "Hurry Up, We're Dreaming",
    duration: 245,
  }),
]

// jsdom has no layout: the virtualizer renders no window until its scroll
// element reports a viewport (see src/test/virtual.tsx).
async function makeRowsVisible(): Promise<void> {
  const el = await screen.findByTestId('virtual-scroll')
  stubViewportRect(el, 480)
  fireResize()
}

// While the search overlay is active the routed view stays MOUNTED (hidden),
// so more than one virtualizer exists and every scroller must be primed.
async function makeAllRowsVisible(): Promise<void> {
  for (const el of await screen.findAllByTestId('virtual-scroll')) {
    stubViewportRect(el, 480)
  }
  fireResize()
}

const SEARCH_ROWS: SearchRow[] = [
  {
    media_type: 'track',
    provider: 'spotify--s',
    item_id: 'T1',
    name: 'Get Lucky',
    uri: null,
    artwork_url: null,
    artist: 'Daft Punk',
    album: 'Random Access Memories',
    duration: 369,
    mb_track_id: null,
    mb_album_id: null,
    mb_artist_id: null,
  },
]

describe('app shell (D3 / FR-1.1, criterion 2)', () => {
  it('renders the drawer sections + Providers tree, the app bar, and the central pane', async () => {
    stubFetch(APP_FETCH_DEFAULTS)
    window.location.hash = '#/library'
    renderApp()
    const nav = await screen.findByRole('navigation', { name: 'Sonduit sections' })
    expect(within(nav).getByRole('link', { name: 'Library' })).toBeInTheDocument()
    // Intent 9 U5/D6: "Listening stats" joins the Library family (FR-1.1).
    expect(within(nav).getByRole('link', { name: 'Listening stats' })).toBeInTheDocument()
    // App-distribution U04: "Status" joins the same family (permanent AND
    // temporary drawer — both render this same SECTIONS list).
    expect(within(nav).getByRole('link', { name: 'Status' })).toBeInTheDocument()
    // Unit-05 step 3: no dead /playlists/smart|static links remain.
    expect(within(nav).queryByRole('link', { name: 'Smart Playlists' })).toBeNull()
    expect(within(nav).queryByRole('link', { name: 'Static Playlists' })).toBeNull()

    // D3: the two playlist sections live in the PlaylistsDrawer — headings
    // + the per-section "New" affordances (unit-06 step 3: smart's New is
    // live — it opens the RuleEditorDialog; the U5 disabled placeholder is
    // replaced).
    const playlists = await screen.findByRole('region', { name: 'Playlists' })
    expect(
      within(playlists).getByRole('heading', { name: 'Static Playlists' }),
    ).toBeInTheDocument()
    expect(
      within(playlists).getByRole('heading', { name: 'Smart Playlists' }),
    ).toBeInTheDocument()
    expect(
      within(playlists).getByRole('button', { name: 'new static playlist' }),
    ).toBeEnabled()
    expect(
      within(playlists).getByRole('button', { name: 'new smart playlist' }),
    ).toBeEnabled()

    // D3: the drawer's Providers section IS the tree (US-02).
    expect(await screen.findByRole('heading', { name: 'Providers' })).toBeInTheDocument()
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('main')).toBeInTheDocument()
  })

  it('titles the app bar with the current view', async () => {
    stubFetch(APP_FETCH_DEFAULTS)
    window.location.hash = '#/library'
    renderApp()
    expect(await screen.findByRole('heading', { level: 1, name: 'Library' })).toBeInTheDocument()
  })

  it('redirects #/ to #/library and renders the Library view', async () => {
    stubFetch((url) =>
      url.startsWith('/api/tracks')
        ? { status: 200, body: { items: [], total: 0 } }
        : { status: 200, body: [] },
    )
    window.location.hash = ''
    renderApp()
    // Unit-05 step 2 retired the placeholder: the live Library view shows
    // its "N of M" header + the dedicated library search field.
    expect(await screen.findByText(/\d+ of \d+/)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'library search' })).toBeInTheDocument()
    // Hash-routed (D1): the redirect lands in the hash, not the pathname.
    expect(window.location.hash).toBe('#/library')
    expect(window.location.pathname).toBe('/')
  })
})

describe('providers tree in the drawer (unit-04, criteria 5/8 + D7)', () => {
  it('lists providers with the inactive state and sends no identity header', async () => {
    const { calls } = stubFetch((url) =>
      url.includes('/api/providers') && !url.includes('/browse')
        ? { status: 200, body: providersList }
        : url.startsWith('/api/tracks')
          ? { status: 200, body: { items: [], total: 0 } }
          : { status: 200, body: [] },
    )
    window.location.hash = '#/library'
    renderApp()
    // The tree section is Box component="section" aria-label="Providers".
    const treeScope = await screen.findByRole('region', { name: 'Providers' })
    expect(await within(treeScope).findByText('Local Files')).toBeInTheDocument()
    expect(within(treeScope).getByText('Spotify')).toBeInTheDocument()
    // Tidal is inactive in the mock MA fixtures → no expand control.
    expect(within(treeScope).queryByRole('button', { name: 'expand Tidal' })).not.toBeInTheDocument()
    expect(within(treeScope).getByRole('button', { name: 'expand Local Files' })).toBeInTheDocument()

    // The client sent no identity header on that fetch (D7 / invariant 25).
    const providerCall = calls.find((call) => call.url.endsWith('/api/providers'))
    const headers = new Headers((providerCall?.init.headers as HeadersInit | undefined) ?? {})
    expect(headers.has('x-remote-user-id')).toBe(false)
  })
})

describe('browse route + app-bar breadcrumb (unit-04, criteria 9–10)', () => {
  it('shows provider/level segments and each segment navigates to its level', async () => {
    stubFetch((url) => {
      if (url.endsWith('/api/providers')) return { status: 200, body: providersList }
      if (url.includes('path=local--1%3A%2F%2FMusic')) return { status: 200, body: LOCAL_MUSIC }
      if (url.includes('/browse')) return { status: 200, body: LOCAL_TOP }
      return { status: 200, body: [] }
    })
    window.location.hash = '#/providers/local--1?path=local--1%3A%2F%2FMusic'
    renderApp()

    // The level renders in the central table.
    await makeRowsVisible()
    expect(await screen.findByText(/Midnight City/)).toBeInTheDocument()

    // Breadcrumb (in the AppBar): one segment per stack level, top = provider name.
    const banner = screen.getByRole('banner')
    expect(await within(banner).findByRole('button', { name: 'Local Files' })).toBeInTheDocument()
    expect(within(banner).getByRole('button', { name: 'Music' })).toBeInTheDocument()

    // Clicking `Local Files` returns to the top level.
    await userEvent.click(within(banner).getByRole('button', { name: 'Local Files' }))
    expect(window.location.hash).toBe('#/providers/local--1?path=local--1%3A%2F%2F')
    await makeRowsVisible()
    expect(await screen.findByText('No Metadata')).toBeInTheDocument()
  })
})

describe('app-bar search (unit-04, criteria 11–12 app half)', () => {
  it('switches the central view to results and back on clear without refetching', async () => {
    const { calls } = stubFetch((url) => {
      if (url.endsWith('/api/providers')) return { status: 200, body: providersList }
      if (url.includes('/api/search')) return { status: 200, body: SEARCH_ROWS }
      if (url.startsWith('/api/tracks')) return { status: 200, body: { items: [], total: 0 } }
      return { status: 200, body: [] }
    })
    window.location.hash = '#/library'
    renderApp()
    // Unit-05 step 2 retired the placeholder; the live Library view's
    // "N of M" header is the mounted-view marker here.
    await screen.findByText(/\d+ of \d+/)

    await userEvent.type(screen.getByRole('textbox', { name: 'search' }), 'Daft')
    // 300 ms debounce (real timers): the results view replaces the Outlet.
    expect(await screen.findByRole('heading', { level: 1, name: 'Search' })).toBeInTheDocument()
    // The hidden Library view keeps its own virtualizer mounted (F4), so
    // wait for the results table to mount too, then prime every scroller.
    await vi.waitFor(() => expect(screen.getAllByTestId('virtual-scroll')).toHaveLength(2))
    await makeAllRowsVisible()
    expect(await screen.findByText('Get Lucky')).toBeInTheDocument()
    // Review round 1 F4: the routed view is now HIDDEN, not unmounted, so
    // the Library header stays in the DOM — visibility, not presence, is the
    // contract (adjusted deliberately with the behaviour change).
    expect(screen.getByText(/\d+ of \d+/)).not.toBeVisible()

    const searchCalls = () => calls.filter((call) => call.url.includes('/api/search')).length
    const before = searchCalls()
    await userEvent.click(screen.getByRole('button', { name: 'clear search' }))
    // Clearing returns to the previous view WITHOUT a search fetch.
    expect(await screen.findByText(/\d+ of \d+/)).toBeVisible()
    expect(searchCalls()).toBe(before)
  })

  // Invariant 27 / review round 1 F4: clearing the search field over a
  // BROWSE route must return the previous level without refetching it —
  // the old `searchActive ? <SearchView/> : <Outlet/>` unmounted BrowseView
  // and remounted (refetched) it on clear.
  it('search over a browse route: type then clear returns the level with NO re-fetch of /browse', async () => {
    const { calls } = stubFetch((url) => {
      if (url.endsWith('/api/providers')) return { status: 200, body: providersList }
      if (url.includes('/api/search')) return { status: 200, body: SEARCH_ROWS }
      if (url.includes('path=local--1%3A%2F%2FMusic')) return { status: 200, body: LOCAL_MUSIC }
      if (url.includes('/browse')) return { status: 200, body: LOCAL_TOP }
      return { status: 200, body: [] }
    })
    window.location.hash = '#/providers/local--1?path=local--1%3A%2F%2FMusic'
    renderApp()
    await makeRowsVisible()
    expect(await screen.findByText(/Midnight City/)).toBeInTheDocument()

    const browseCalls = () =>
      calls.filter((call) => call.url.includes('/providers/local--1/browse')).length
    expect(browseCalls()).toBe(1)

    await userEvent.type(screen.getByRole('textbox', { name: 'search' }), 'Daft')
    expect(await screen.findByRole('heading', { level: 1, name: 'Search' })).toBeInTheDocument()
    // Wait for the debounced fetch to have ANSWERED (the results table
    // mounts only then — its scroller does not exist before).
    await vi.waitFor(() => expect(screen.getAllByTestId('virtual-scroll')).toHaveLength(2))
    await makeAllRowsVisible()
    expect(await screen.findByText('Get Lucky')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'clear search' }))
    expect(await screen.findByText(/Midnight City/)).toBeVisible()
    expect(browseCalls()).toBe(1)
  })
})

// ---------------------------------------------------------------------------
// U6 (multi-user-ui-stats unit 06, unit-06 step 2): the header chip, asserted
// where it actually renders — the app bar. Appended; the pins above are
// UNMODIFIED. APP_FETCH_DEFAULTS answers /api/whoami with `[]`, which is not
// the WhoamiOut shape, so every existing test here renders the app with NO chip
// (the malformed-body arm) — that is why adding the chip did not disturb the
// app-bar search or drawer pins.
// ---------------------------------------------------------------------------

describe('whoami chip (intent 9 D6/U6)', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    window.location.hash = ''
  })

  it('renders the proxy display name in the app bar', async () => {
    stubFetch((url) =>
      url.endsWith('/api/whoami')
        ? { status: 200, body: { user_id: 'ha-1', display_name: 'Marlene', is_default: false } }
        : APP_FETCH_DEFAULTS(url),
    )
    renderApp()
    expect(await screen.findByTestId('whoami-chip')).toHaveTextContent('Marlene')
  })

  it('renders the user id when the proxy sent no display name', async () => {
    stubFetch((url) =>
      url.endsWith('/api/whoami')
        ? { status: 200, body: { user_id: 'ha-1', display_name: null, is_default: false } }
        : APP_FETCH_DEFAULTS(url),
    )
    renderApp()
    expect(await screen.findByTestId('whoami-chip')).toHaveTextContent('ha-1')
  })

  it('renders Sonduit for the default user instead of the literal string default', async () => {
    stubFetch((url) =>
      url.endsWith('/api/whoami')
        ? { status: 200, body: { user_id: 'default', display_name: null, is_default: true } }
        : APP_FETCH_DEFAULTS(url),
    )
    renderApp()
    expect(await screen.findByTestId('whoami-chip')).toHaveTextContent('Sonduit')
  })

  it('renders nothing when whoami fails, leaving the rest of the shell working', async () => {
    stubFetch((url) =>
      url.endsWith('/api/whoami')
        ? { status: 500, body: { error: { type: 'db_error', detail: 'unreadable' } } }
        : APP_FETCH_DEFAULTS(url),
    )
    renderApp()
    // The shell is up (the nav link proves the app mounted) and the chip is absent.
    expect(await screen.findByRole('link', { name: 'Library' })).toBeInTheDocument()
    expect(screen.queryByTestId('whoami-chip')).toBeNull()
  })
})

// ---------------------------------------------------------------------------
// App-distribution U04: the Status item + its route, asserted where they
// actually render. Appended; the pins above are UNMODIFIED.
// ---------------------------------------------------------------------------

describe('status route + drawer item (app-distribution U04)', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    window.location.hash = ''
  })

  it('the drawer\'s Status link navigates to #/status and the view reads /api/ma/status', async () => {
    const { calls } = stubFetch((url) =>
      url.endsWith('/api/ma/status')
        ? {
            status: 200,
            body: {
              token_present: false,
              token_source: 'none',
              base_url: 'http://homeassistant:2291',
              stream_base_url: null,
            },
          }
        : APP_FETCH_DEFAULTS(url),
    )
    window.location.hash = '#/library'
    renderApp()

    const nav = await screen.findByRole('navigation', { name: 'Sonduit sections' })
    await userEvent.click(within(nav).getByRole('link', { name: 'Status' }))

    // Hash-routed like its siblings (D1), titled by the route's handle, and the
    // warning arm is what the reader lands on with no token configured.
    expect(window.location.hash).toBe('#/status')
    expect(await screen.findByRole('heading', { level: 1, name: 'Status' })).toBeInTheDocument()
    expect(await screen.findByTestId('ma-not-connected-alert')).toBeInTheDocument()
    expect(calls.some((call) => call.url === '/api/ma/status')).toBe(true)
  })
})
