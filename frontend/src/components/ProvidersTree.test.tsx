import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { MemoryRouter, useLocation } from 'react-router-dom'
import ProvidersTree from './ProvidersTree'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { ma503, providersList } from '../test/fixtures'
import type { BrowseRow } from '../lib/types'

// Unit-04 step 2 (criteria 5–8): the drawer Providers tree against a
// stubbed fetch (D9's named mechanism) — lazy levels + cache, the 300-child
// cap, the scope toggle (optimistic PUT + revert), refresh, MA-down.

function browseRow(
  overrides: Partial<BrowseRow> & Pick<BrowseRow, 'name' | 'is_folder'>,
): BrowseRow {
  return {
    item_id: overrides.name,
    provider: 'local--1',
    media_type: overrides.is_folder ? null : 'track',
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

const musicRow = browseRow({
  name: 'Music',
  is_folder: true,
  path: 'local--1://Music',
  item_id: 'fld-music',
})
const noMetadataRow = browseRow({
  name: 'No Metadata',
  is_folder: false,
  path: 'local--1://No Metadata',
  item_id: 'trk-nometa',
})
const midnightRow = browseRow({
  name: 'Midnight City',
  is_folder: false,
  path: 'local--1://Music/Midnight City',
  item_id: 'trk-midnight',
})

function ok(body: unknown): StubResponse {
  return { status: 200, body }
}

interface StubMode {
  providers: StubResponse
  browseTop: StubResponse
  browseDeep: StubResponse
  putConfig: StubResponse
  refresh: StubResponse
}

function defaultMode(overrides: Partial<StubMode> = {}): StubMode {
  return {
    providers: ok(providersList),
    browseTop: ok([musicRow, noMetadataRow]),
    browseDeep: ok([midnightRow]),
    putConfig: ok({ provider_id: 'x', enabled: true, updated_at: '2026-10-29T00:00:00Z' }),
    refresh: ok([]),
    ...overrides,
  }
}

// Routes every request through the mutable `mode` so a test can flip
// responses mid-flight (MA recovery, failing PUT) without re-stubbing.
function makeStub(mode: StubMode = defaultMode()) {
  const { calls } = stubFetch((url) => {
    if (url.endsWith('/providers/refresh')) return mode.refresh
    if (url.endsWith('/config')) return mode.putConfig
    if (url.includes('/browse')) return url.includes('path=') ? mode.browseDeep : mode.browseTop
    if (url.endsWith('/providers')) return mode.providers
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  return { calls }
}

function renderTree() {
  return render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <ProvidersTree />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

function LocationDisplay() {
  const location = useLocation()
  return <div data-testid="location">{location.pathname + location.search}</div>
}

function renderTreeAt(entry: string) {
  return render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter initialEntries={[entry]}>
        <ProvidersTree />
        <LocationDisplay />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

const browseCalls = (urls: string[]) => urls.filter((url) => url.includes('/browse'))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// Unit spec, criterion 5: "Tree listing (vitest, stubbed GET /providers):
// all providers listed; inactive ones disabled (no expand control);
// out-of-scope ones dimmed with the switch unchecked (tests)."
describe('ProvidersTree — criterion 5: listing states', () => {
  it('lists all providers; inactive has no expand control; out-of-scope is dimmed and unchecked', async () => {
    const listed = providersList.map((p) =>
      p.provider_id === 'spotify--s' ? { ...p, in_scope: false } : p,
    )
    makeStub(defaultMode({ providers: ok(listed) }))
    renderTree()

    expect(await screen.findByText('Local Files')).toBeInTheDocument()
    expect(screen.getByText('Spotify')).toBeInTheDocument()
    expect(screen.getByText('Tidal')).toBeInTheDocument()

    // Local Files (active + in scope) is the only expandable node.
    expect(screen.getByRole('button', { name: 'expand Local Files' })).toBeInTheDocument()

    // Tidal is inactive → dimmed, no expand control.
    const tidalRow = screen.getByTestId('provider-row-tidal--t')
    expect(tidalRow).toHaveStyle({ opacity: '0.5' })
    expect(within(tidalRow).queryByRole('button', { name: 'expand Tidal' })).toBeNull()

    // Spotify is out of scope → dimmed, unchecked switch, not expandable.
    const spotifyRow = screen.getByTestId('provider-row-spotify--s')
    expect(spotifyRow).toHaveStyle({ opacity: '0.5' })
    expect(within(spotifyRow).getByRole('switch', { name: 'scope Spotify' })).not.toBeChecked()
    expect(within(spotifyRow).queryByRole('button', { name: 'expand Spotify' })).toBeNull()
  })
})

// Unit spec, criterion 6: "Lazy levels (vitest): expanding a provider
// fetches exactly one level (assert the fetch: providers/{id}/browse without
// path for the top level); expanding a folder fetches with its full path;
// re-expanding a cached level performs no fetch; Refresh clears the cache
// (next expansion refetches) (tests)."
describe('ProvidersTree — criterion 6: lazy levels + cache', () => {
  it('one fetch per level on first expansion, encoded full path deeper, cached on re-expand, cleared by refresh', async () => {
    const { calls } = makeStub()
    renderTree()
    await screen.findByRole('button', { name: 'expand Local Files' })

    await userEvent.click(screen.getByRole('button', { name: 'expand Local Files' }))
    expect(await screen.findByText('Music')).toBeInTheDocument()

    // Exactly one level fetch, no path query for the top level.
    expect(browseCalls(calls.map((c) => c.url))).toEqual(['/api/providers/local--1/browse'])

    // Folder child expansion fetches with the encoded full path.
    await userEvent.click(screen.getByRole('button', { name: 'expand Music' }))
    expect(await screen.findByText('Midnight City')).toBeInTheDocument()
    expect(calls.map((c) => c.url)).toContain(
      '/api/providers/local--1/browse?path=local--1%3A%2F%2FMusic',
    )

    // Collapse + re-expand: served from the cache, no new fetch.
    const before = calls.length
    await userEvent.click(screen.getByRole('button', { name: 'expand Music' }))
    await userEvent.click(screen.getByRole('button', { name: 'expand Music' }))
    expect(calls.length).toBe(before)

    // Refresh clears the cache: the next expansion refetches the top level.
    await userEvent.click(screen.getByRole('button', { name: 'refresh providers' }))
    await waitFor(() => expect(screen.queryByText('Midnight City')).toBeNull())
    await userEvent.click(screen.getByRole('button', { name: 'expand Local Files' }))
    expect(await screen.findByText('Music')).toBeInTheDocument()
    expect(browseCalls(calls.map((c) => c.url))).toEqual([
      '/api/providers/local--1/browse',
      '/api/providers/local--1/browse?path=local--1%3A%2F%2FMusic',
      '/api/providers/local--1/browse',
    ])
  })
})

// Unit spec, criterion 7: "300-cap (vitest): a stubbed level with 350
// children renders 300 child nodes + the 'showing 300 of 350' note row."
describe('ProvidersTree — criterion 7: 300-child cap', () => {
  it('renders the first 300 of 350 children plus the cap note', async () => {
    const rows = Array.from({ length: 350 }, (_, index) =>
      browseRow({
        name: `child-${index}`,
        is_folder: true,
        path: `local--1://child-${index}`,
        item_id: `c-${index}`,
      }),
    )
    makeStub(defaultMode({ browseTop: ok(rows) }))
    renderTree()
    await userEvent.click(await screen.findByRole('button', { name: 'expand Local Files' }))

    expect(screen.getAllByRole('button', { name: /^expand child-/ })).toHaveLength(300)
    expect(screen.getByText('child-0')).toBeInTheDocument()
    expect(screen.queryByText('child-349')).toBeNull()
    expect(
      screen.getByText('showing 300 of 350 — use the table for the full level'),
    ).toBeInTheDocument()
  })
})

// Unit spec, criterion 6 (scope + refresh half): "toggling the switch calls
// PUT /providers/{id}/config with {enabled: false} (and true back) and
// updates the node state; the Refresh icon calls POST /providers/refresh and
// refetches the provider list; a failed PUT reverts the local state."
describe('ProvidersTree — criterion 6: scope toggle + refresh', () => {
  it('scope switch PUTs {"enabled":false}/{true} and updates the node', async () => {
    const { calls } = makeStub()
    renderTree()
    const sw = await screen.findByRole('switch', { name: 'scope Spotify' })
    expect(sw).toBeChecked()

    await userEvent.click(sw)
    expect(sw).not.toBeChecked() // optimistic flip before the response
    await waitFor(() =>
      expect(
        calls
          .filter((c) => c.url === '/api/providers/spotify--s/config')
          .map((c) => [c.init.method, c.init.body, JSON.stringify(c.init.headers)]),
      ).toEqual([['PUT', '{"enabled":false}', '{"content-type":"application/json"}']]),
    )
    expect(sw).not.toBeChecked()

    await userEvent.click(sw)
    await waitFor(() =>
      expect(
        calls
          .filter((c) => c.url === '/api/providers/spotify--s/config')
          .map((c) => [c.init.body, c.init.method]),
      ).toEqual([
        ['{"enabled":false}', 'PUT'],
        ['{"enabled":true}', 'PUT'],
      ]),
    )
    expect(sw).toBeChecked()
  })

  it('a failed PUT reverts the switch', async () => {
    const mode = defaultMode()
    makeStub(mode)
    renderTree()
    const sw = await screen.findByRole('switch', { name: 'scope Spotify' })

    mode.putConfig = { status: 500, body: { detail: 'boom' } }
    // fireEvent (sync): the optimistic flip is observable before the stub's
    // rejection is processed — then the failed PUT must revert it.
    fireEvent.click(sw)
    expect(sw).not.toBeChecked() // optimistic
    await waitFor(() => expect(sw).toBeChecked()) // reverted
  })

  it('refresh POSTs /providers/refresh and refetches the provider list', async () => {
    const { calls } = makeStub()
    renderTree()
    await screen.findByRole('button', { name: 'refresh providers' })
    expect(calls.filter((c) => c.url === '/api/providers')).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'refresh providers' }))
    await waitFor(() =>
      expect(
        calls
          .filter((c) => c.url === '/api/providers/refresh')
          .map((c) => c.init.method),
      ).toEqual(['POST']),
    )
    await waitFor(() => expect(calls.filter((c) => c.url === '/api/providers')).toHaveLength(2))
  })
})

// Unit spec, criterion 8: "MA-down (vitest): a stubbed 503 {"error":
// {"type": "ma_unavailable", …}} on providers/browse renders the Alert with
// a working Retry (retry re-issues the fetch) in the affected section."
describe('ProvidersTree — criterion 8: MA-down', () => {
  it('provider list 503 ma_unavailable → Alert; Retry re-issues, list renders when MA recovers', async () => {
    const mode = defaultMode({ providers: { status: 503, body: ma503 } })
    const { calls } = makeStub(mode)
    renderTree()

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('ma_unavailable')
    expect(screen.queryByText('Local Files')).toBeNull()

    const retry = screen.getByRole('button', { name: 'retry providers' })
    const before = calls.length
    await userEvent.click(retry)
    await waitFor(() => expect(calls.length).toBeGreaterThan(before))
    expect(screen.getByRole('alert')).toBeInTheDocument()

    mode.providers = ok(providersList)
    await userEvent.click(retry)
    expect(await screen.findByText('Local Files')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('level fetch 503 ma_unavailable → Alert; Retry re-issues the level fetch', async () => {
    const mode = defaultMode({ browseTop: { status: 503, body: ma503 } })
    const { calls } = makeStub(mode)
    renderTree()
    await userEvent.click(await screen.findByRole('button', { name: 'expand Local Files' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('ma_unavailable')

    const before = calls.length
    await userEvent.click(screen.getByRole('button', { name: 'retry providers' }))
    await waitFor(() => expect(calls.length).toBeGreaterThan(before))
    expect(browseCalls(calls.map((c) => c.url))).toEqual([
      '/api/providers/local--1/browse',
      '/api/providers/local--1/browse',
    ])
    expect(screen.getByRole('alert')).toBeInTheDocument()
  })

  // Review round 1 F3: a level Retry that RECOVERS must clear the Alert (the
  // shipped bug left the stale error up over the successfully loaded level).
  // Mirrors the provider-list recovery test above.
  it('level Retry after MA recovers clears the Alert and renders the level', async () => {
    const mode = defaultMode({ browseTop: { status: 503, body: ma503 } })
    const { calls } = makeStub(mode)
    renderTree()
    await userEvent.click(await screen.findByRole('button', { name: 'expand Local Files' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('ma_unavailable')

    mode.browseTop = ok([musicRow, noMetadataRow])
    await userEvent.click(screen.getByRole('button', { name: 'retry providers' }))
    expect(await screen.findByText('Music')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(browseCalls(calls.map((c) => c.url))).toEqual([
      '/api/providers/local--1/browse',
      '/api/providers/local--1/browse',
    ])
  })
})

// Invariant 27 / review round 1 F1: the `..` row is not an ordinary folder.
// Its own `path`/`provider` are fixture noise (the stub gives them the fake
// "root"/"wrong" values) — it gets no expand control, and its label
// navigates to the COMPUTED parent of the containing level.
describe('ProvidersTree — the `..` row (invariant 27)', () => {
  it('has no expand control; the label navigates to the computed parent, no-op at the provider top', async () => {
    const dotDotFakeTop = browseRow({
      name: '..',
      is_folder: true,
      path: 'root',
      provider: 'library',
      item_id: 'root',
    })
    const dotDotFakeDeep = browseRow({
      name: '..',
      is_folder: true,
      path: 'wrong://nope',
      provider: 'filesystem',
      item_id: 'back',
    })
    makeStub(
      defaultMode({
        browseTop: ok([dotDotFakeTop, musicRow, noMetadataRow]),
        browseDeep: ok([dotDotFakeDeep, midnightRow]),
      }),
    )
    renderTreeAt('/library')

    await userEvent.click(await screen.findByRole('button', { name: 'expand Local Files' }))
    expect(await screen.findByText('Music')).toBeInTheDocument()

    // No expand control on `..` (it is not a folder you can open).
    expect(screen.queryByRole('button', { name: 'expand ..' })).toBeNull()

    // Top level: the `..` label is a no-op (its fake "root" path is ignored).
    await userEvent.click(screen.getByRole('button', { name: /^\.\.$/ }))
    expect(screen.getByTestId('location').textContent).toBe('/library')

    // Deeper level: `..` navigates to parentBrowsePath(container path) =
    // `local--1://` — NOT the row's own "wrong://nope".
    await userEvent.click(screen.getByRole('button', { name: 'expand Music' }))
    expect(await screen.findByText('Midnight City')).toBeInTheDocument()
    const dotDots = screen.getAllByRole('button', { name: /^\.\.$/ })
    expect(dotDots).toHaveLength(2)
    await userEvent.click(dotDots[1])
    expect(screen.getByTestId('location').textContent).toBe(
      '/providers/local--1?path=local--1%3A%2F%2F',
    )
  })
})
