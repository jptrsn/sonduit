import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { PlaylistView } from './PlaylistView'
import { PLAYLISTS_CHANGED_EVENT } from '../components/PlaylistsDrawer'
import { stubFetch } from '../test/fetch-stub'
import type { FetchCall, StubResponse } from '../test/fetch-stub'
import { fireResize, stubViewportRect } from '../test/virtual'
import { playlist404 } from '../test/fixtures'
import type { PlaylistItemRow, PlaylistOut } from '../lib/types'

// Unit-05 step 4, criterion 6 (vitest half): the playlist items view —
// dense position order (1-based display), static per-row Remove (DELETE →
// 204 → refetch + PLAYLISTS_CHANGED_EVENT) and Move up/down (PATCH → the
// full updated list REPLACES rows with no extra GET, no seam dispatch),
// the 404 playlist_not_found Alert, the structured mutation-error Snackbar,
// and smart's read-only rows (no item-actions buttons, no star radios).
// Row shapes mirror backend/app/api/playlists.py PlaylistItemOut.

const NOW = '2026-10-27T14:13:37.261359Z'
const VIEWPORT_HEIGHT = 480

function itemRow(id: number, title: string, overrides: Partial<PlaylistItemRow> = {}): PlaylistItemRow {
  return {
    id,
    position: 0, // the fake server re-densifies on every response
    provider: 'local--1',
    provider_item_id: `seed-${id}`,
    title,
    artist: null,
    album: null,
    duration: 240 + id,
    artwork_url: null,
    play_count: id,
    skip_count: 0,
    rating: 0,
    date_added: NOW,
    last_played: null,
    last_skipped: null,
    ...overrides,
  }
}

function detailOut(isSmart: boolean): PlaylistOut & { rules?: unknown } {
  return {
    id: 1,
    name: 'Road Trip',
    is_smart: isSmart,
    track_count: 0,
    created_at: NOW,
    updated_at: NOW,
    ...(isSmart ? { rules: { logic: 'ALL', conditions: [] } } : {}),
  }
}

interface StubState {
  items: PlaylistItemRow[]
  detail: StubResponse
  patch: StubResponse | null // null → the simulated move (full re-densified list)
  play?: StubResponse | null // null → the default play success (U4 picker)
}

// U4 picker fixtures (mirror of app/api/playback.py PlayerOut / PlayPlanOut).
const PICKER_PLAYERS = [
  { player_id: 'kitchen-speaker', name: 'Kitchen', available: true, powered: true },
  { player_id: 'bedroom-speaker', name: 'Bedroom', available: false, powered: false },
]
const PLAY_BODY = {
  selector: 'playlist',
  playlist: { id: 1, name: 'Road Trip', is_smart: false },
  generated_at: '2026-10-27T14:13:37.261359Z',
  items: [],
  queue: { queue_id: 'q-1', state: 'playing', current_index: 0 },
}

// Stateful fake over the frozen playlist-items surface: the items array is
// the server truth — GETs answer it densely renumbered, DELETE removes,
// PATCH splices and returns the FULL updated list (the D7 contract).
function makeStub(overrides: Partial<StubState> = {}) {
  const state: StubState = {
    items: [itemRow(1, 'Alpha'), itemRow(2, 'Beta'), itemRow(3, 'Gamma')],
    detail: { status: 200, body: detailOut(false) },
    patch: null,
    ...overrides,
  }
  const dense = () => state.items.map((row, index) => ({ ...row, position: index }))
  const { calls } = stubFetch((url, callIndex) => {
    const call = calls[callIndex]
    const method = call?.init.method ?? 'GET'
    if (url === '/api/playlists/1') {
      return state.detail
    }
    if (url === '/api/playlists/1/items') {
      if (method === 'GET') {
        return { status: 200, body: dense() }
      }
      if (method === 'PATCH') {
        if (state.patch !== null) {
          return state.patch
        }
        const body = JSON.parse(String(call?.init.body)) as { track_id: number; position: number }
        const from = state.items.findIndex((row) => row.id === body.track_id)
        if (from === -1) {
          return {
            status: 404,
            body: {
              error: { type: 'playlist_item_not_found', detail: `item ${body.track_id} not found` },
            },
          }
        }
        const next = [...state.items]
        const [moved] = next.splice(from, 1)
        if (moved !== undefined) {
          next.splice(body.position, 0, moved)
        }
        state.items = next
        return { status: 200, body: dense() }
      }
    }
  const del = /^\/api\/playlists\/1\/items\/(\d+)$/.exec(url)
  if (del !== null && del[1] !== undefined && method === 'DELETE') {
    state.items = state.items.filter((row) => row.id !== Number(del[1]))
    return { status: 204, body: undefined }
  }
  if (url === '/api/players' && method === 'GET') {
    return { status: 200, body: PICKER_PLAYERS }
  }
  if (url === '/api/playback-plan/play' && method === 'POST') {
    return state.play ?? { status: 200, body: PLAY_BODY }
  }
  return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  return { calls, state }
}

const methodCalls = (calls: FetchCall[], url: string, method: string) =>
  calls.filter((call) => call.url === url && (call.init.method ?? 'GET') === method)

function renderView() {
  return render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter initialEntries={['/playlists/1']}>
        <Routes>
          <Route path="/playlists/:playlistId" element={<PlaylistView />} />
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  )
}

// jsdom has no layout (the makeRowsVisible pattern from LibraryView.test).
async function rowsVisible(): Promise<HTMLElement> {
  const el = await screen.findByTestId('virtual-scroll')
  stubViewportRect(el, VIEWPORT_HEIGHT, 0)
  fireResize()
  return el
}

function tableCells(): string[][] {
  return Array.from(document.querySelectorAll('tbody tr[data-index]')).map((tr) =>
    Array.from(tr.querySelectorAll('td')).map((td) => td.textContent ?? ''),
  )
}

const titleColumn = (cells: string[][]) => cells.map((cells) => cells[2])
const positionColumn = (cells: string[][]) => cells.map((cells) => cells[0])

let changeEvents = 0
const onChanged = () => {
  changeEvents += 1
}

beforeEach(() => {
  changeEvents = 0
  window.addEventListener(PLAYLISTS_CHANGED_EVENT, onChanged)
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.removeEventListener(PLAYLISTS_CHANGED_EVENT, onChanged)
})

describe('PlaylistView — static items table (criterion 6)', () => {
  it('renders positions 1,2,3 in dense order, the em-dash name join, and interactive stars (70 → 3.5)', async () => {
    const { calls } = makeStub({
      items: [
        itemRow(1, 'Alpha'),
        itemRow(2, 'Beta', { artist: 'Celine', album: 'Boat', rating: 70 }),
        itemRow(3, 'Gamma'),
      ],
    })
    renderView()
    const el = await rowsVisible()

    // Parallel fetch: detail AND items were both requested.
    expect(calls.map((call) => call.url)).toEqual(
      expect.arrayContaining(['/api/playlists/1', '/api/playlists/1/items']),
    )

    const cells = tableCells()
    expect(positionColumn(cells)).toEqual(['1', '2', '3'])
    expect(titleColumn(cells)).toEqual(['Alpha', 'Beta — Celine — Boat', 'Gamma'])
    // duration (241 s → 4:01) and plays columns.
    expect(cells[0]?.[3]).toBe('4:01')
    expect(cells[0]?.[4]).toBe('1')

    // Interactive stars: the checked radio carries the 0–5 value (3.5 for
    // rating 70 — the frozen mapping).
    const betaRow = screen.getByText('Beta — Celine — Boat').closest('tr') as HTMLElement
    const checked = within(betaRow)
      .getAllByRole('radio')
      .filter((radio) => (radio as HTMLInputElement).checked)
      .map((radio) => (radio as HTMLInputElement).value)
    expect(checked).toEqual(['3.5'])
    expect(within(betaRow).getAllByRole('radio').length).toBeGreaterThan(0)
    expect(el).toBeInTheDocument()
  })

  it('Remove on the middle item DELETEs it, refetches, renumbers the survivors to 1,2, and dispatches the seam', async () => {
    const { calls } = makeStub()
    renderView()
    await rowsVisible()
    const itemsGets = () => methodCalls(calls, '/api/playlists/1/items', 'GET')
    expect(itemsGets()).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'item actions Beta' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Remove' }))

    await waitFor(() => expect(methodCalls(calls, '/api/playlists/1/items/2', 'DELETE')).toHaveLength(1))
    // 204 → items refetch (the GET count grows; positions are server truth).
    await waitFor(() => expect(itemsGets()).toHaveLength(2))
    await waitFor(() => {
      const cells = tableCells()
      expect(titleColumn(cells)).toEqual(['Alpha', 'Gamma'])
      expect(positionColumn(cells)).toEqual(['1', '2'])
    })
    // Membership changed → the drawer refresh seam fires exactly once.
    expect(changeEvents).toBe(1)
  })

  it('Move down on the first PATCHes {"track_id":1,"position":1}, replaces rows without a GET, and fires no seam; Move up is disabled on the first, Move down on the last', async () => {
    const { calls } = makeStub()
    renderView()
    await rowsVisible()
    const itemsGets = () => methodCalls(calls, '/api/playlists/1/items', 'GET')

    await userEvent.click(screen.getByRole('button', { name: 'item actions Alpha' }))
    const moveUp = await screen.findByRole('menuitem', { name: 'Move up' })
    expect(moveUp).toHaveAttribute('aria-disabled', 'true') // position 0
    await userEvent.click(screen.getByRole('menuitem', { name: 'Move down' }))

    await waitFor(() => expect(methodCalls(calls, '/api/playlists/1/items', 'PATCH')).toHaveLength(1))
    const patch = methodCalls(calls, '/api/playlists/1/items', 'PATCH')[0]
    expect(patch?.init.body).toBe('{"track_id":1,"position":1}')
    // The PATCH body (the full updated list) REPLACES rows — no extra GET.
    await waitFor(() => expect(titleColumn(tableCells())).toEqual(['Beta', 'Alpha', 'Gamma']))
    expect(positionColumn(tableCells())).toEqual(['1', '2', '3'])
    expect(itemsGets()).toHaveLength(1)
    // A move does not change membership → no seam dispatch.
    expect(changeEvents).toBe(0)

    // Move down on the LAST row is disabled.
    await userEvent.click(screen.getByRole('button', { name: 'item actions Gamma' }))
    await waitFor(() =>
      expect(screen.getByRole('menuitem', { name: 'Move down' })).toHaveAttribute(
        'aria-disabled',
        'true',
      ),
    )
  })

  it('an empty static playlist renders the table empty state with a 0 count', async () => {
    makeStub({ items: [] })
    renderView()
    await rowsVisible()
    expect(screen.getByText('0 tracks')).toBeInTheDocument()
    expect(screen.getByText('No rows to display')).toBeInTheDocument()
  })
})

describe('PlaylistView — error states (criterion 6)', () => {
  it('a 404 playlist_not_found renders an Alert naming the type', async () => {
    makeStub({ detail: { status: 404, body: playlist404 } })
    renderView()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardError')
    expect(alert).toHaveTextContent('playlist_not_found')
    expect(alert).toHaveTextContent('playlist 999 not found')
  })

  it('a failed PATCH (404 playlist_item_not_found) shows the structured detail in a Snackbar and leaves the rows unchanged', async () => {
    const { calls } = makeStub({
      patch: {
        status: 404,
        body: { error: { type: 'playlist_item_not_found', detail: 'item 1 not in playlist 1' } },
      },
    })
    renderView()
    await rowsVisible()

    await userEvent.click(screen.getByRole('button', { name: 'item actions Alpha' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Move down' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardError')
    expect(alert).toHaveTextContent('item 1 not in playlist 1')
    expect(methodCalls(calls, '/api/playlists/1/items', 'PATCH')).toHaveLength(1)
    // Rows unchanged: still Alpha, Beta, Gamma at 1,2,3.
    expect(titleColumn(tableCells())).toEqual(['Alpha', 'Beta', 'Gamma'])
    expect(positionColumn(tableCells())).toEqual(['1', '2', '3'])
  })
})

describe('PlaylistView — smart playlist is read-only', () => {
  it('renders no item-actions buttons and zero star radios (even for a rated row)', async () => {
    const { calls } = makeStub({
      detail: { status: 200, body: detailOut(true) },
      items: [itemRow(1, 'Alpha', { rating: 70 }), itemRow(2, 'Beta'), itemRow(3, 'Gamma')],
    })
    renderView()
    await rowsVisible()

    expect(await screen.findByText('Road Trip')).toBeInTheDocument()
    expect(screen.getByText('smart — computed membership')).toBeInTheDocument()
    expect(screen.queryAllByRole('button', { name: /^item actions/ })).toHaveLength(0)
    // RatingStars readOnly: zero radios even for the rating-70 row.
    expect(screen.queryAllByRole('radio')).toHaveLength(0)
    // The rows still render (computed membership, dense 1-based display).
    expect(titleColumn(tableCells())).toEqual(['Alpha', 'Beta', 'Gamma'])
    expect(positionColumn(tableCells())).toEqual(['1', '2', '3'])
    // DELETE/PATCH were never issued for smart.
    expect(calls.filter((call) => (call.init.method ?? 'GET') !== 'GET')).toHaveLength(0)
  })
})

describe('PlaylistView — "Play on…" header launch (unit-04 criterion 3)', () => {
  const playPosts = (calls: FetchCall[]) =>
    calls.filter(
      (call) => call.url === '/api/playback-plan/play' && call.init.method === 'POST',
    )

  async function launchViaHeader(): Promise<void> {
    await userEvent.click(screen.getByRole('button', { name: 'Play on…' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Kitchen')).toBeInTheDocument()
    expect(within(dialog).getByText('unavailable')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Kitchen' }))
  }

  it('static: header "Play on…" → picker → Kitchen → EXACTLY ONE POST {player_id, playlist_id} + success Snackbar', async () => {
    const { calls } = makeStub()
    renderView()
    await rowsVisible()
    await launchViaHeader()
    await waitFor(() => expect(playPosts(calls)).toHaveLength(1))
    expect(JSON.parse(String(playPosts(calls)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      playlist_id: 1,
    })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardSuccess')
    expect(alert).toHaveTextContent('Playing on “Kitchen”')
  })

  it('smart: header "Play on…" exists and launches the same {playlist_id} play', async () => {
    const { calls } = makeStub({
      detail: { status: 200, body: detailOut(true) },
      items: [itemRow(1, 'Alpha'), itemRow(2, 'Beta')],
    })
    renderView()
    await rowsVisible()
    expect(await screen.findByText('smart — computed membership')).toBeInTheDocument()
    await launchViaHeader()
    await waitFor(() => expect(playPosts(calls)).toHaveLength(1))
    expect(JSON.parse(String(playPosts(calls)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      playlist_id: 1,
    })
  })

  it('smart item row keeps the THREE context actions (invariant 29) and "Play on…" posts {player_id, track_id}', async () => {
    const { calls } = makeStub({
      detail: { status: 200, body: detailOut(true) },
      items: [itemRow(1, 'Alpha'), itemRow(2, 'Beta')],
    })
    renderView()
    await rowsVisible()
    fireEvent.contextMenu(screen.getByText('Alpha').closest('tr') as HTMLElement)
    const menu = await screen.findByRole('menu')
    expect(within(menu).getAllByRole('menuitem')).toHaveLength(3)
    expect(within(menu).getByRole('menuitem', { name: 'New playlist with this track' })).toBeInTheDocument()
    expect(within(menu).getByRole('menuitem', { name: 'Add to playlist…' })).toBeInTheDocument()
    await userEvent.click(within(menu).getByRole('menuitem', { name: 'Play on…' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Kitchen' }))
    await waitFor(() => expect(playPosts(calls)).toHaveLength(1))
    // Row id (the tracks-table id behind the item row), not the playlist.
    expect(JSON.parse(String(playPosts(calls)[0]?.init.body))).toEqual({
      player_id: 'kitchen-speaker',
      track_id: 1,
    })
  })

  it('static item row context menu also carries the three actions (invariant 29, static kind)', async () => {
    makeStub()
    renderView()
    await rowsVisible()
    fireEvent.contextMenu(screen.getByText('Beta').closest('tr') as HTMLElement)
    const menu = await screen.findByRole('menu')
    const items = within(menu).getAllByRole('menuitem')
    expect(items).toHaveLength(3)
    expect(items.map((item) => item.textContent)).toEqual([
      'New playlist with this track',
      'Add to playlist…',
      'Play on…',
    ])
  })
})
