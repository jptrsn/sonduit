import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import {
  PLAYLIST_ITEMS_UPDATED_EVENT,
  TrackContextMenu,
  payloadFromBrowseRow,
  payloadFromSearchRow,
  payloadFromTrackRow,
} from './TrackContextMenu'
import { PLAYLISTS_CHANGED_EVENT } from './PlaylistsDrawer'
import { BrowseView } from '../views/BrowseView'
import { LibraryView } from '../views/LibraryView'
import { stubFetch } from '../test/fetch-stub'
import type { FetchCall, StubResponse } from '../test/fetch-stub'
import { fireResize, stubViewportRect } from '../test/virtual'
import { playlist404, kind400, ma502 } from '../test/fixtures'
import type {
  BrowseRow,
  ItemPayload,
  PlaylistItemRow,
  PlaylistOut,
  SearchRow,
  TrackRow,
} from '../lib/types'

// Unit-05 step 5, criteria 7–10 (vitest half): the D6 context menu — the
// two one-call flows (instant create = ONE POST /playlists {name,
// is_smart: false, items:[identity]}; add-to = statics-only dialog + ONE
// POST /playlists/{id}/items with the items-updated broadcast), the
// blank-name gate (zero POSTs), the structured-error Snackbar, and the
// overflow-button/right-click parity (criterion 10) probed through the
// real BrowseView and LibraryView wiring. Menu/identity shapes mirror the
// frozen backend/app/api/playlists.py (ItemPayload, PlaylistOut,
// PlaylistItemOut).

const NOW = '2026-10-27T14:13:37.261359Z'
const PROVIDER = 'local--1'
const IMAGEPROXY_URL = `http://127.0.0.1:12291/imageproxy/${'ef56'.repeat(16)}`
const VIEWPORT_HEIGHT = 480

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

// The Midnight City fixture row (BrowseView.test's normalized fixture): the
// candidate carries mb_*/uri extras that must NEVER reach the payload.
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
const musicFolder = browseRow({
  item_id: 'Music',
  name: 'Music',
  media_type: 'folder',
  is_folder: true,
  path: 'local--1://Music',
  uri: 'local--1://Music',
})
const MUSIC_LEVEL = [musicFolder, midnightCity]

// The seven identity fields, verbatim from the candidate (no mb_*/uri).
const MIDNIGHT_IDENTITY: ItemPayload = {
  provider: PROVIDER,
  provider_item_id: 'f-1',
  title: 'Midnight City',
  artist: 'M83',
  album: "Hurry Up, We're Dreaming",
  duration: 245,
  artwork_url: IMAGEPROXY_URL,
}

// U4 criterion 1 (review round 1): a SearchResult-shaped row (backend/
// app/ma/models.py) — name IS the title, item_id IS the provider item id,
// no `track` candidate object. The artist variant exercises the non-track →
// null → no-menu rule (the payloadFromBrowseRow parity).
function searchRow(
  partial: Partial<SearchRow> & Pick<SearchRow, 'item_id' | 'name'>,
): SearchRow {
  return {
    media_type: 'track',
    provider: PROVIDER,
    uri: null,
    artwork_url: null,
    artist: null,
    album: null,
    duration: null,
    mb_track_id: null,
    mb_album_id: null,
    mb_artist_id: null,
    ...partial,
  }
}
const getLucky = searchRow({
  item_id: 'track-1',
  name: 'Get Lucky',
  provider: 'spotify--s',
  artist: 'Daft Punk',
  album: 'Random Access Memories',
  duration: 369,
})
const getLuckyIdentity: ItemPayload = {
  provider: 'spotify--s',
  provider_item_id: 'track-1',
  title: 'Get Lucky',
  artist: 'Daft Punk',
  album: 'Random Access Memories',
  duration: 369,
  artwork_url: null,
}

function playlistOut(id: number, name: string, isSmart: boolean): PlaylistOut {
  return {
    id,
    name,
    is_smart: isSmart,
    track_count: isSmart ? 0 : 1,
    created_at: NOW,
    updated_at: NOW,
  }
}

function itemRow(id: number, title: string): PlaylistItemRow {
  return {
    id,
    position: 0,
    provider: PROVIDER,
    provider_item_id: `seed-${id}`,
    title,
    artist: null,
    album: null,
    duration: 245,
    artwork_url: null,
    play_count: 0,
    skip_count: 0,
    rating: 0,
    date_added: NOW,
    last_played: null,
    last_skipped: null,
  }
}

function libraryRow(id: number, title: string): TrackRow {
  return {
    id,
    provider: PROVIDER,
    provider_item_id: `seed-${id}`,
    title,
    artist: null,
    album: null,
    duration: 245,
    artwork_url: null,
    play_count: 0,
    skip_count: 0,
    rating: 0,
    date_added: NOW,
    last_played: null,
    last_skipped: null,
  }
}

interface MenuStubOptions {
  playlists?: PlaylistOut[]
  create?: StubResponse
  add?: StubResponse
}

// The U4 picker fixtures (mirror of app/api/playback.py PlayerOut; the same
// two fixture players the picker spec uses — Kitchen enabled, Bedroom
// disabled).
const PICKER_PLAYERS = [
  { player_id: 'kitchen-speaker', name: 'Kitchen', available: true, powered: true },
  { player_id: 'bedroom-speaker', name: 'Bedroom', available: false, powered: false },
]
const PLAY_BODY = {
  selector: 'playlist',
  playlist: null,
  generated_at: NOW,
  items: [],
  queue: { queue_id: 'q-1', state: 'playing', current_index: 0 },
}

// Fake server over the frozen playlist surface: GET /playlists (the add
// dialog's list), POST /playlists (instant create, 201), POST
// /playlists/{id}/items (add-to, 200 = full updated membership) — plus the
// browse/tracks level data for the two view probes and (U4) GET /players +
// POST /playback-plan/play for the "Play on…" picker probes.
function stubMenu(opts: MenuStubOptions = {}) {
  const playlists = opts.playlists ?? [playlistOut(3, 'Road Trip', false), playlistOut(4, 'Brainy', true)]
  const created: StubResponse = opts.create ?? { status: 201, body: playlistOut(7, 'From Browse', false) }
  const added: StubResponse = opts.add ?? { status: 200, body: [itemRow(9, 'Midnight City')] }
  const { calls } = stubFetch((url, callIndex) => {
    const method = calls[callIndex]?.init.method ?? 'GET'
    if (url === '/api/playlists') {
      return method === 'POST' ? created : { status: 200, body: playlists }
    }
    if (/^\/api\/playlists\/\d+\/items$/.test(url) && method === 'POST') {
      return added
    }
    if (url === '/api/players' && method === 'GET') {
      return { status: 200, body: PICKER_PLAYERS }
    }
    if (url === '/api/playback-plan/play' && method === 'POST') {
      return { status: 200, body: PLAY_BODY }
    }
    if (url.startsWith('/api/providers/')) {
      return { status: 200, body: MUSIC_LEVEL }
    }
    if (url.startsWith('/api/tracks')) {
      const rows = [libraryRow(11, 'Library Probe'), libraryRow(12, 'Library Two')]
      return { status: 200, body: { items: rows, total: rows.length } }
    }
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  const postTo = (url: string) =>
    calls.filter((call: FetchCall) => call.url === url && call.init.method === 'POST')
  return { calls, postTo }
}

function LocationDisplay() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname}</div>
}

// Direct menu render with a mock anchor, under ThemeProvider + MemoryRouter
// (the contract's integration surface). The harness owns open-state the way
// the views do: onClose nulls the anchor AND identity pair (the LibraryView/
// BrowseView menu state verbatim), so the unit test observes the same
// snapshot discipline the production views impose.
function renderMenu(identity: ItemPayload | null) {
  const anchor = document.createElement('div')
  document.body.appendChild(anchor)
  function Stateful() {
    const [menu, setMenu] = useState<{
      anchor: HTMLElement
      identity: ItemPayload | null
    } | null>({
      anchor,
      identity,
    })
    return (
      <TrackContextMenu
        anchor={menu?.anchor ?? null}
        identity={menu?.identity ?? null}
        onClose={() => setMenu(null)}
      />
    )
  }
  render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter initialEntries={['/library']}>
        <Routes>
          <Route path="/library" element={<Stateful />} />
          <Route path="/playlists/:playlistId" element={<LocationDisplay />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  )
  return { anchor }
}

let changeEvents = 0
let itemEvents: Array<{ playlistId: number; items: PlaylistItemRow[] }> = []
const onChange = () => {
  changeEvents += 1
}
const onItems = (event: Event) => {
  itemEvents.push((event as CustomEvent<{ playlistId: number; items: PlaylistItemRow[] }>).detail)
}

beforeEach(() => {
  changeEvents = 0
  itemEvents = []
  window.addEventListener(PLAYLISTS_CHANGED_EVENT, onChange)
  window.addEventListener(PLAYLIST_ITEMS_UPDATED_EVENT, onItems)
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.removeEventListener(PLAYLISTS_CHANGED_EVENT, onChange)
  window.removeEventListener(PLAYLIST_ITEMS_UPDATED_EVENT, onItems)
})

async function openMenuViaItem(name: string): Promise<HTMLElement> {
  await userEvent.click(await screen.findByRole('menuitem', { name }))
  return screen.findByRole('dialog')
}

describe('TrackContextMenu — payload adapters (D6 identity)', () => {
  it('payloadFromBrowseRow takes the candidate fields verbatim; null candidate → null identity (no menu)', () => {
    expect(payloadFromBrowseRow(midnightCity)).toEqual(MIDNIGHT_IDENTITY)
    expect(payloadFromBrowseRow(musicFolder)).toBeNull()
    expect(payloadFromBrowseRow(browseRow({ item_id: 'x', name: 'T', media_type: 'track' }))).toBeNull()
    const row = libraryRow(11, 'Library Probe')
    // U4: the track-row payload now also carries the row's tracks-table id
    // ({track_id} selector for "Play on…"); the D6 POST bodies strip it
    // (pinned by the wire-shape cases below).
    expect(payloadFromTrackRow(row)).toEqual({
      track_id: 11,
      provider: PROVIDER,
      provider_item_id: 'seed-11',
      title: 'Library Probe',
      artist: null,
      album: null,
      duration: 245,
      artwork_url: null,
    })
  })

  it('payloadFromSearchRow maps the SearchResult fields (name→title, item_id→provider_item_id); non-track → null (no menu)', () => {
    expect(payloadFromSearchRow(getLucky)).toEqual(getLuckyIdentity)
    expect(payloadFromSearchRow(searchRow({ item_id: 'a-1', name: 'Daft Punk', media_type: 'artist' }))).toBeNull()
    expect(payloadFromSearchRow(searchRow({ item_id: 'al-1', name: 'RAM', media_type: 'album' }))).toBeNull()
  })

  it('a null identity opens no menu at all (non-track browse row)', async () => {
    stubMenu()
    renderMenu(null)
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.queryByRole('menuitem')).toBeNull()
  })
})

describe('TrackContextMenu — instant create (criterion 7)', () => {
  it('name "From Browse" → EXACTLY one POST /playlists with the identity verbatim → seam event + success Snackbar + Open navigates', async () => {
    const { postTo } = stubMenu()
    renderMenu(MIDNIGHT_IDENTITY)

    const dialog = await openMenuViaItem('New playlist with this track')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'playlist name' }), 'From Browse')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create' }))

    await waitFor(() => expect(postTo('/api/playlists')).toHaveLength(1))
    // Exactly one POST round trip (the frozen one-call instant-create).
    const body = JSON.parse(String(postTo('/api/playlists')[0]?.init.body)) as Record<string, unknown>
    expect(body).toEqual({ name: 'From Browse', is_smart: false, items: [MIDNIGHT_IDENTITY] })
    // items[0] = the browse candidate's seven fields, no mb_*/uri extras.
    expect(body.items).toStrictEqual([MIDNIGHT_IDENTITY])

    // Drawer refetch through the frozen seam.
    expect(changeEvents).toBe(1)
    // Success Snackbar with the navigation offer (the dialog is closed, so
    // the Snackbar is in the a11y tree; the "Open" action is the Snackbar's
    // action slot — a sibling of the Alert).
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardSuccess')
    expect(alert).toHaveTextContent('Created “From Browse”')
    await userEvent.click(screen.getByRole('button', { name: 'Open' }))
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/playlists/7'))
  })

  it('blank/whitespace/over-long names keep Create disabled and issue zero POSTs (criterion 5 gate)', async () => {
    const { calls, postTo } = stubMenu()
    renderMenu(MIDNIGHT_IDENTITY)

    const dialog = await openMenuViaItem('New playlist with this track')
    const name = within(dialog).getByRole('textbox', { name: 'playlist name' })
    const create = within(dialog).getByRole('button', { name: 'Create' })
    expect(create).toBeDisabled()
    await userEvent.type(name, '   ')
    expect(create).toBeDisabled()
    // Implicit form submission (Enter) is the request path — the client-side
    // gate means a blank/trimmed-blank name still never leaves the dialog.
    await userEvent.type(name, '{Enter}')
    await waitFor(() =>
      expect(calls.filter((call) => call.url === '/api/playlists')).toHaveLength(0),
    )
    await userEvent.clear(name)
    await userEvent.type(name, 'x'.repeat(201))
    expect(create).toBeDisabled()
    await userEvent.type(name, '{Enter}')
    expect(postTo('/api/playlists')).toHaveLength(0)
    expect(calls.filter((call) => call.url === '/api/playlists')).toHaveLength(0)
  })

  it('a failed create (400 static_playlist_no_rules) surfaces the structured detail in an error Snackbar', async () => {
    stubMenu({ create: { status: 400, body: kind400 } })
    renderMenu(MIDNIGHT_IDENTITY)

    const dialog = await openMenuViaItem('New playlist with this track')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'playlist name' }), 'Bad')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create' }))

    // The dialog stays open on failure (the drawer convention), so the
    // Modal aria-hides the rest of the document — the Snackbar is observed
    // by text + severity class rather than byRole('alert') (the
    // PlaylistsDrawer.test convention).
    const message = await screen.findByText('static playlists carry no rules')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(changeEvents).toBe(0)
  })
})

describe('TrackContextMenu — add to playlist (criterion 8)', () => {
  it('dialog lists ONLY the static playlist, confirm → one POST /playlists/3/items with the identity, both events, success Snackbar', async () => {
    const { calls, postTo } = stubMenu()
    renderMenu(MIDNIGHT_IDENTITY)

    await openMenuViaItem('Add to playlist…')
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByRole('radio', { name: 'Road Trip' })).toBeInTheDocument()
    // The !is_smart filter: the smart playlist is not listed (D6/D3).
    expect(within(dialog).queryByRole('radio', { name: 'Brainy' })).toBeNull()
    // One GET /playlists drives the list.
    expect(
      calls.filter((call) => call.url === '/api/playlists' && (call.init.method ?? 'GET') === 'GET'),
    ).toHaveLength(1)

    const add = within(dialog).getByRole('button', { name: 'Add' })
    expect(add).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Road Trip' }))
    expect(add).toBeEnabled()
    await userEvent.click(add)

    await waitFor(() => expect(postTo('/api/playlists/3/items')).toHaveLength(1))
    expect(
      JSON.parse(String(postTo('/api/playlists/3/items')[0]?.init.body)) as Record<string, unknown>,
    ).toEqual({ items: [MIDNIGHT_IDENTITY] })

    // Drawer seam AND the items-updated broadcast carrying the 200 body.
    await waitFor(() => expect(itemEvents).toHaveLength(1))
    expect(itemEvents[0]?.playlistId).toBe(3)
    expect(itemEvents[0]?.items).toEqual([itemRow(9, 'Midnight City')])
    expect(changeEvents).toBe(1)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardSuccess')
  })

  it('no static playlists → the hint + create affordance (opens the New-playlist dialog with the same identity), zero POSTs', async () => {
    const { calls, postTo } = stubMenu({ playlists: [playlistOut(4, 'Brainy', true)] })
    renderMenu(MIDNIGHT_IDENTITY)

    await openMenuViaItem('Add to playlist…')
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/no static playlists/i)).toBeInTheDocument()
    expect(within(dialog).queryByRole('radio')).toBeNull()
    expect(
      calls.filter((call) => call.url === '/api/playlists' && call.init.method === 'POST'),
    ).toHaveLength(0)

    // The affordance opens the instant-create dialog; its create POST still
    // carries the same identity (the flow is one-call from either entry).
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create playlist' }))
    const createDialog = await screen.findByRole('dialog')
    await userEvent.type(
      within(createDialog).getByRole('textbox', { name: 'playlist name' }),
      'From Browse',
    )
    await userEvent.click(within(createDialog).getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(postTo('/api/playlists')).toHaveLength(1))
    expect(
      JSON.parse(String(postTo('/api/playlists')[0]?.init.body)) as { items: unknown },
    ).toEqual({ name: 'From Browse', is_smart: false, items: [MIDNIGHT_IDENTITY] })
  })

  it('a failed add (404 playlist_not_found) surfaces the structured detail in an error Snackbar', async () => {
    stubMenu({ add: { status: 404, body: playlist404 } })
    renderMenu(MIDNIGHT_IDENTITY)

    await openMenuViaItem('Add to playlist…')
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('radio', { name: 'Road Trip' }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add' }))

    // Dialog stays open on failure → Snackbar observed by text + class (see
    // the create-failure note above).
    const message = await screen.findByText('playlist 999 not found')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(changeEvents).toBe(0)
    expect(itemEvents).toHaveLength(0)
  })
})

describe('TrackContextMenu — "Play on…" picker (unit-04 criteria 1/2/4)', () => {
  // A track-row identity: the payloadFromTrackRow shape, track_id included.
  const trackIdentity = payloadFromTrackRow(libraryRow(11, 'Library Probe'))

  const playPosts = (postTo: (url: string) => FetchCall[]) => postTo('/api/playback-plan/play')

  async function openPicker(via: string): Promise<HTMLElement> {
    await userEvent.click(await screen.findByRole('menuitem', { name: via }))
    return screen.findByRole('dialog')
  }

  async function pickKitchen(dialog: HTMLElement): Promise<void> {
    await userEvent.click(within(dialog).getByRole('button', { name: 'Kitchen' }))
  }

  it('the menu carries exactly THREE items — both D6 originals verbatim + "Play on…" (invariant 29)', async () => {
    stubMenu()
    renderMenu(trackIdentity)
    const menu = await screen.findByRole('menu')
    const items = within(menu).getAllByRole('menuitem')
    expect(items).toHaveLength(3)
    expect(items.map((item) => item.textContent)).toEqual([
      'New playlist with this track',
      'Add to playlist…',
      'Play on…',
    ])
  })

  it('"Play on…" with a track_id-bearing identity → dialog opens → Kitchen → ONE POST {player_id, track_id}', async () => {
    const { postTo } = stubMenu()
    renderMenu(trackIdentity)
    const dialog = await openPicker('Play on…')
    expect(within(dialog).getByText('Bedroom')).toBeInTheDocument()
    await pickKitchen(dialog)
    await waitFor(() => expect(playPosts(postTo)).toHaveLength(1))
    expect(JSON.parse(String(playPosts(postTo)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      track_id: 11,
    })
    // The picker's own success Snackbar reports and the dialog closes.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardSuccess')
    expect(alert).toHaveTextContent('Playing on “Kitchen”')
  })

  it('"Play on…" with a browse-style identity (no track_id) → POST {player_id, provider, item_id}', async () => {
    const { postTo } = stubMenu()
    renderMenu(MIDNIGHT_IDENTITY)
    const dialog = await openPicker('Play on…')
    await pickKitchen(dialog)
    await waitFor(() => expect(playPosts(postTo)).toHaveLength(1))
    expect(JSON.parse(String(playPosts(postTo)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      provider: PROVIDER,
      item_id: 'f-1',
    })
  })

  it('search-derived identity (criterion 1): menu opens with THREE items → "Play on…" → Kitchen → ONE POST {player_id, provider, item_id}, never track_id', async () => {
    const { postTo } = stubMenu()
    const identity = payloadFromSearchRow(getLucky)
    expect(identity).not.toBeNull()
    renderMenu(identity)
    const menu = await screen.findByRole('menu')
    expect(within(menu).getAllByRole('menuitem')).toHaveLength(3)
    const dialog = await openPicker('Play on…')
    await pickKitchen(dialog)
    await waitFor(() => expect(playPosts(postTo)).toHaveLength(1))
    const body = JSON.parse(String(playPosts(postTo)[0]?.init.body)) as Record<string, unknown>
    expect(body).toEqual({
      player_id: 'kitchen-speaker',
      provider: 'spotify--s',
      item_id: 'track-1',
    })
    expect(body).not.toHaveProperty('track_id')
  })

  it('the snapshot survives the menu closing: identity nulled at close, playOn still uses the clicked row', async () => {
    // renderMenu's onClose nulls the anchor AND identity the moment the
    // menu closes (the views' pattern, state-driven) — the picker must
    // still carry the clicked row through its click-time snapshot.
    const { postTo } = stubMenu()
    renderMenu(trackIdentity)
    const dialog = await openPicker('Play on…')
    await pickKitchen(dialog)
    await waitFor(() => expect(playPosts(postTo)).toHaveLength(1))
    expect(JSON.parse(String(playPosts(postTo)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      track_id: 11,
    })
  })

  it('the two D6 flows POST the frozen 7-field wire body even from a track_id-bearing payload (strip)', async () => {
    const { postTo } = stubMenu()
    renderMenu(trackIdentity)
    const dialog = await openPicker('New playlist with this track')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'playlist name' }), 'Strip me')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(postTo('/api/playlists')).toHaveLength(1))
    const body = JSON.parse(String(postTo('/api/playlists')[0]?.init.body)) as {
      items: Record<string, unknown>[]
    }
    // Verbatim seven fields — and track_id is ABSENT from the wire body.
    expect(body.items[0]).toEqual({
      provider: PROVIDER,
      provider_item_id: 'seed-11',
      title: 'Library Probe',
      artist: null,
      album: null,
      duration: 245,
      artwork_url: null,
    })
    expect(body.items[0]).not.toHaveProperty('track_id')
  })

  it('add-to flow POSTs the frozen wire body from a track_id-bearing payload (strip)', async () => {
    const { postTo } = stubMenu()
    renderMenu(trackIdentity)
    await openPicker('Add to playlist…')
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(await within(dialog).findByRole('radio', { name: 'Road Trip' }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add' }))
    await waitFor(() => expect(postTo('/api/playlists/3/items')).toHaveLength(1))
    const body = JSON.parse(String(postTo('/api/playlists/3/items')[0]?.init.body)) as {
      items: Record<string, unknown>[]
    }
    expect(body.items[0]).not.toHaveProperty('track_id')
    expect(Object.keys(body.items[0] ?? {}).sort()).toEqual(
      ['album', 'artist', 'artwork_url', 'duration', 'provider', 'provider_item_id', 'title'],
    )
  })

  it('a play failure (502 ma_error) surfaces the detail while the menu-triggered dialog stays open', async () => {
    const { calls } = stubFetch((url, callIndex) => {
      const method = calls[callIndex]?.init.method ?? 'GET'
      if (url === '/api/players') {
        return { status: 200, body: PICKER_PLAYERS }
      }
      if (url === '/api/playback-plan/play' && method === 'POST') {
        return { status: 502, body: ma502 }
      }
      return { status: 404, body: { error: { type: 'not_found', detail: url } } }
    })
    void calls
    renderMenu(trackIdentity)
    const dialog = await openPicker('Play on…')
    await pickKitchen(dialog)
    const message = await screen.findByText(ma502.error.detail)
    expect(message.closest('.MuiAlert-root')).toHaveClass('MuiAlert-standardError')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('TrackContextMenu — trigger parity via the real views (criterion 10)', () => {
  async function primeTable(expected: string): Promise<void> {
    const scroller = await screen.findByTestId('virtual-scroll')
    stubViewportRect(scroller, VIEWPORT_HEIGHT, 50 * 56)
    fireResize()
    await screen.findByText(expected)
  }

  // U4 (criterion 1, invariant 29): exactly THREE MenuItems — the two D6
  // originals verbatim plus "Play on…" — on every row kind.
  async function expectBothActions(): Promise<void> {
    const menu = await screen.findByRole('menu')
    const items = within(menu).getAllByRole('menuitem')
    expect(items).toHaveLength(3)
    expect(within(menu).getByRole('menuitem', { name: 'New playlist with this track' })).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Play on…' })).toBeInTheDocument()
  }

  it('BrowseView: the "row actions" IconButton and the row right-click open the SAME three-item menu (track rows only)', async () => {
    stubMenu()
    render(
      <MemoryRouter initialEntries={['/providers/local--1?path=local--1%3A%2F%2FMusic']}>
        <Routes>
          <Route path="/providers/:providerId" element={<BrowseView />} />
        </Routes>
      </MemoryRouter>,
    )
    await primeTable("Midnight City — M83 — Hurry Up, We're Dreaming")

    // Only track rows carry the slot (this level has exactly one track).
    expect(screen.getAllByRole('button', { name: 'row actions' })).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'row actions' }))
    await expectBothActions()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())

    // Right-click the track row → the same menu (same three items).
    fireEvent.contextMenu(
      screen.getByText("Midnight City — M83 — Hurry Up, We're Dreaming").closest('tr') as HTMLElement,
    )
    await expectBothActions()

    // Folder rows: neither trigger exists / opens.
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    fireEvent.contextMenu(screen.getByText('Music').closest('tr') as HTMLElement)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('LibraryView: one "row actions" IconButton per row, both triggers open the same menu', async () => {
    stubMenu()
    render(
      <ThemeProvider theme={createTheme()}>
        <MemoryRouter>
          <LibraryView />
        </MemoryRouter>
      </ThemeProvider>,
    )
    await primeTable('Library Probe')

    const row = screen.getByText('Library Probe', { exact: true }).closest('tr') as HTMLElement
    // Every Library row is a track → every row has exactly one button.
    expect(within(row).getAllByRole('button', { name: 'row actions' })).toHaveLength(1)

    await userEvent.click(within(row).getByRole('button', { name: 'row actions' }))
    await expectBothActions()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())

    fireEvent.contextMenu(row)
    await expectBothActions()
  })

  it('the wired submit survives the menu closing under the open dialog (e2e regression: onClose nulls the anchor/identity pair)', async () => {
    const { postTo } = stubMenu()
    render(
      <MemoryRouter initialEntries={['/providers/local--1?path=local--1%3A%2F%2FMusic']}>
        <Routes>
          <Route path="/providers/:providerId" element={<BrowseView />} />
        </Routes>
      </MemoryRouter>,
    )
    await primeTable("Midnight City — M83 — Hurry Up, We're Dreaming")

    fireEvent.contextMenu(
      screen.getByText("Midnight City — M83 — Hurry Up, We're Dreaming").closest('tr') as HTMLElement,
    )
    await expectBothActions()
    await userEvent.click(screen.getByRole('menuitem', { name: 'New playlist with this track' }))
    const createDialog = await screen.findByRole('dialog')
    await userEvent.type(
      within(createDialog).getByRole('textbox', { name: 'playlist name' }),
      'From Browse',
    )
    await userEvent.click(within(createDialog).getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(postTo('/api/playlists')).toHaveLength(1))
    expect(
      JSON.parse(String(postTo('/api/playlists')[0]?.init.body)) as Record<string, unknown>,
    ).toEqual({ name: 'From Browse', is_smart: false, items: [MIDNIGHT_IDENTITY] })
    expect(changeEvents).toBe(1)
  })
})
