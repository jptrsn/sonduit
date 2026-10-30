import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { BrowseView } from './BrowseView'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { fireResize, stubViewportRect } from '../test/virtual'
import type { BrowseRow } from '../lib/types'

// Unit-04 step 3, criteria 9–10: the central BrowseView table mirrors the
// selected MA browse level (D3/D4) — frozen BrowseRow shape from
// backend/app/ma/models.py, level data mirroring the normalized
// backend/tests/ma_fixtures.py BROWSE fixtures (LOCAL = "local--1").
//
// Routing choice: MemoryRouter + <Routes> (the contract's second option).
// The hash router reads window.location.hash; a MemoryRouter keeps hash state
// out of the jsdom global and observes navigation reliably through the
// LocationDisplay below (the orchestrator wires the real hash route in
// App.tsx/router.tsx; App.test.tsx already pins hash driving for the shell).

const PROVIDER = 'local--1'
// Normalized artwork_url for the LOCAL fixture track (PROXY_LOCAL = "ef56"*16,
// served by the e2e mock MA on :12291).
const IMAGEPROXY_URL = `http://127.0.0.1:12291/imageproxy/${'ef56'.repeat(16)}`

function browseRow(partial: Partial<BrowseRow> & Pick<BrowseRow, 'item_id' | 'name'>): BrowseRow {
  return {
    provider: PROVIDER,
    media_type: null,
    is_folder: false,
    path: null,
    uri: null,
    artwork_url: null,
    title: null,
    artist: null,
    album: null,
    duration: null,
    track: null,
    ...partial,
  }
}

// BROWSE[f"{LOCAL}://"] after normalize_browse_item(): the fixture's top-level
// `..` row carries the fake path "root" (the reason up-navigation is computed).
const dotDotTop = browseRow({
  item_id: 'root',
  provider: 'library',
  name: '..',
  media_type: 'folder',
  is_folder: true,
  path: 'root',
})
const musicFolder = browseRow({
  item_id: 'Music',
  name: 'Music',
  media_type: 'folder',
  is_folder: true,
  path: 'local--1://Music',
  uri: 'local--1://Music',
})
const noMetadata = browseRow({
  item_id: 'f-2',
  name: 'No Metadata',
  media_type: 'track',
  uri: 'local--1://track/f-2',
  title: 'No Metadata',
  duration: 0,
  track: {
    provider: PROVIDER,
    provider_item_id: 'f-2',
    title: 'No Metadata',
    artist: null,
    album: null,
    duration: 0,
    artwork_url: null,
    mb_track_id: null,
    mb_album_id: null,
    mb_artist_id: null,
    uri: 'local--1://track/f-2',
  },
})
// BROWSE[f"{LOCAL}://Music"]: `..` (path = provider root) + LOCAL_TRACK.
const dotDotMusic = browseRow({
  item_id: 'back',
  provider: 'filesystem',
  name: '..',
  media_type: 'folder',
  is_folder: true,
  path: 'local--1://',
  uri: 'local--1://',
})
const midnightCity = browseRow({
  item_id: 'f-1',
  name: 'Midnight City',
  media_type: 'track',
  uri: 'local--1://track/f-1',
  artwork_url: IMAGEPROXY_URL,
  title: 'Midnight City',
  artist: 'M83',
  album: "Hurry Up, We're Dreaming",
  duration: 245,
  track: {
    provider: PROVIDER,
    provider_item_id: 'f-1',
    title: 'Midnight City',
    artist: 'M83',
    album: "Hurry Up, We're Dreaming",
    duration: 245,
    artwork_url: IMAGEPROXY_URL,
    mb_track_id: '1a2b3c4d-0008-4a2b-8c3d-0000000000a8',
    mb_album_id: '1a2b3c4d-0006-4a2b-8c3d-0000000000a6',
    mb_artist_id: '1a2b3c4d-0007-4a2b-8c3d-0000000000a7',
    uri: 'local--1://track/f-1',
  },
})

const TOP_LEVEL = [dotDotTop, musicFolder, noMetadata]
const MUSIC_LEVEL = [dotDotMusic, midnightCity]

function respondBrowse(url: string): StubResponse {
  const path = new URL(url, 'http://localhost/').searchParams.get('path')
  if (path === null || path === 'local--1://') {
    return { status: 200, body: TOP_LEVEL }
  }
  if (path === 'local--1://Music') {
    return { status: 200, body: MUSIC_LEVEL }
  }
  return { status: 404, body: { error: { type: 'unknown_path', detail: String(path) } } }
}

function LocationDisplay() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname + location.search}</div>
}

function renderView(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/providers/:providerId" element={<BrowseView />} />
      </Routes>
      <LocationDisplay />
    </MemoryRouter>,
  )
}

// jsdom has no layout: the virtualizer renders no items until the scroll
// element reports a viewport (src/test/virtual.tsx).
async function primeRows(expected: string | RegExp): Promise<void> {
  const scroller = await screen.findByTestId('virtual-scroll')
  stubViewportRect(scroller, 480, 50 * 56)
  fireResize()
  await screen.findByText(expected)
}

function locationText(): string {
  return screen.getByTestId('location').textContent ?? ''
}

function clickRow(text: string | RegExp): Promise<void> {
  const cell = screen.getByText(text)
  const row = cell.closest('tr') as HTMLElement
  return userEvent.click(row)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// Criterion 9: "selecting Local Files → the central table shows its top level
// (Music folder + the 'No Metadata' track from the fixture)".
describe('BrowseView — criterion 9: level navigation', () => {
  it('fetches the top level WITHOUT a path query and shows the Music folder + No Metadata track', async () => {
    const { calls } = stubFetch(respondBrowse)
    renderView('/providers/local--1')

    await primeRows('Music')
    expect(screen.getByText('No Metadata')).toBeInTheDocument()
    expect(screen.getAllByText('folder')).toHaveLength(2)
    expect(screen.getByText('0:00')).toBeInTheDocument()

    expect(calls[0]?.url).toBe('/api/providers/local--1/browse')
    expect(locationText()).toBe('/providers/local--1')
  })

  it('clicking the Music folder navigates to ?path=local--1%3A%2F%2FMusic and shows Midnight City (criterion 10: title — artist — album, duration 245 → 4:05, exact artwork src)', async () => {
    const { calls } = stubFetch(respondBrowse)
    renderView('/providers/local--1')
    await primeRows('Music')
    await clickRow('Music')

    expect(locationText()).toBe('/providers/local--1?path=local--1%3A%2F%2FMusic')
    expect(calls[1]?.url).toBe('/api/providers/local--1/browse?path=local--1%3A%2F%2FMusic')

    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")
    expect(screen.getByText('4:05')).toBeInTheDocument()
    expect(screen.getByText('track')).toBeInTheDocument()
    const img = screen.getByTestId('artwork-img')
    expect(img).toHaveAttribute('src', IMAGEPROXY_URL)
    expect(img).toHaveAttribute('alt', 'Midnight City')
    // The `..` folder row of this level shows the em-dash duration.
    expect(screen.getByText('—')).toBeInTheDocument()
  })

  it('clicking the fixture `..` row at Music navigates up to path=local--1%3A%2F%2F (computed, not the row path) and refetches the top level', async () => {
    const { calls } = stubFetch(respondBrowse)
    renderView('/providers/local--1')
    await primeRows('Music')
    await clickRow('Music')
    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")

    await clickRow('..')
    expect(locationText()).toBe('/providers/local--1?path=local--1%3A%2F%2F')
    expect(calls[2]?.url).toBe('/api/providers/local--1/browse?path=local--1%3A%2F%2F')
    await primeRows('Music')
  })

  it('the `..` row at the provider top level is a no-op (no navigation, no refetch)', async () => {
    const { calls } = stubFetch(respondBrowse)
    renderView('/providers/local--1?path=local--1%3A%2F%2F')
    await primeRows('Music')

    await clickRow('..')
    expect(locationText()).toBe('/providers/local--1?path=local--1%3A%2F%2F')
    expect(calls).toHaveLength(1)
  })

  // Review round 1 F2 (invariant 27): `..` from a TWO-segment path must
  // navigate to the SLASHLESS parent — the old local parentPath kept the
  // separator (`local--1://Music/`), which matches no MA browse path. The
  // responder below is the negative control: any other path 404s, so the
  // trailing-slash parent would land on the error Alert instead of the
  // Music level (the second primeRows then fails).
  it('clicking `..` from a two-segment path navigates to the slashless parent', async () => {
    const albumFolder = browseRow({
      item_id: 'AL1',
      name: 'Album',
      media_type: 'folder',
      is_folder: true,
      path: 'local--1://Music/Album',
      uri: 'local--1://Music/Album',
    })
    // The row's own `..` path is fake again — only the computed one counts.
    const deepLevel = [
      browseRow({
        item_id: 'back2',
        provider: 'filesystem',
        name: '..',
        media_type: 'folder',
        is_folder: true,
        path: 'WRONG',
      }),
      albumFolder,
    ]
    const { calls } = stubFetch((url) => {
      const path = new URL(url, 'http://localhost/').searchParams.get('path')
      if (path === 'local--1://Music/Album') return { status: 200, body: deepLevel }
      if (path === 'local--1://Music') return { status: 200, body: MUSIC_LEVEL }
      return { status: 404, body: { error: { type: 'unknown_path', detail: String(path) } } }
    })
    renderView('/providers/local--1?path=local--1%3A%2F%2FMusic%2FAlbum')
    await primeRows('Album')

    await clickRow('..')
    expect(locationText()).toBe('/providers/local--1?path=local--1%3A%2F%2FMusic')
    expect(calls[1]?.url).toBe('/api/providers/local--1/browse?path=local--1%3A%2F%2FMusic')
    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")
  })

  it('media rows never navigate', async () => {
    const { calls } = stubFetch(respondBrowse)
    renderView('/providers/local--1?path=local--1%3A%2F%2FMusic')
    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")

    await clickRow("Midnight City — M83 — Hurry Up, We're Dreaming")
    expect(locationText()).toBe('/providers/local--1?path=local--1%3A%2F%2FMusic')
    expect(calls).toHaveLength(1)
  })
})

// MA-down states (D3) + empty/loading (frozen BrowseView states contract).
describe('BrowseView — states', () => {
  it('MA-down (503 ma_unavailable) renders an Alert with a Retry that re-issues the fetch', async () => {
    const { calls } = stubFetch(() => ({
      status: 503,
      body: { error: { type: 'ma_unavailable', detail: 'connection refused' } },
    }))
    renderView('/providers/local--1')

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('ma_unavailable')
    expect(calls).toHaveLength(1)

    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await vi.waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1]?.url).toBe('/api/providers/local--1/browse')
    expect(await screen.findByRole('alert')).toHaveTextContent('ma_unavailable')
  })

  it('a structured non-MA error (404 provider_disabled) renders an Alert naming the type, without Retry', async () => {
    stubFetch(() => ({
      status: 404,
      body: { error: { type: 'provider_disabled', detail: "provider 'local--1' is not in scope" } },
    }))
    renderView('/providers/local--1')

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('provider_disabled')
    expect(within(alert).queryByRole('button', { name: 'Retry' })).toBeNull()
  })

  it('empty rows fall through to the table empty state', async () => {
    stubFetch(() => ({ status: 200, body: [] }))
    renderView('/providers/local--1')
    expect(await screen.findByText('No rows to display')).toBeInTheDocument()
  })

  it('shows the loading state until the level arrives', async () => {
    let respond!: (response: Response) => void
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            respond = resolve
          }),
      ),
    )
    renderView('/providers/local--1')

    expect(await screen.findByText('Loading…')).toBeInTheDocument()
    await act(async () => {
      respond(
        new Response(JSON.stringify(TOP_LEVEL), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      )
    })
    await primeRows('Music')
  })
})

// Criterion 10 (unit-05 step 5): both triggers (button + contextmenu) open
// the SAME D6 menu with the two frozen actions; folder rows get neither.
describe('BrowseView — track-row actions (D6 menu)', () => {
  const expectBothActions = (menu: HTMLElement): void => {
    expect(
      within(menu).getByRole('menuitem', { name: 'New playlist with this track' }),
    ).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
  }

  it('the track row has a "row actions" IconButton opening the D6 menu with both actions', async () => {
    stubFetch(respondBrowse)
    renderView('/providers/local--1?path=local--1%3A%2F%2FMusic')
    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")

    const button = screen.getByRole('button', { name: 'row actions' })
    // Only track rows carry the slot (this level has exactly one track).
    expect(screen.getAllByRole('button', { name: 'row actions' })).toHaveLength(1)

    await userEvent.click(button)
    expectBothActions(await screen.findByRole('menu'))
  })

  it('right-click opens the D6 menu on a track row, not on a folder row', async () => {
    stubFetch(respondBrowse)
    renderView('/providers/local--1?path=local--1%3A%2F%2FMusic')
    await primeRows("Midnight City — M83 — Hurry Up, We're Dreaming")

    fireEvent.contextMenu(screen.getByText('..').closest('tr') as HTMLElement)
    expect(screen.queryByRole('menu')).toBeNull()

    fireEvent.contextMenu(
      screen.getByText("Midnight City — M83 — Hurry Up, We're Dreaming").closest('tr') as HTMLElement,
    )
    expectBothActions(await screen.findByRole('menu'))
  })
})
