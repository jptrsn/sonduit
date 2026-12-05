import { afterEach, describe, expect, it, vi } from 'vitest'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { grammar422, kind400, ma502, ma503, playlist404, playlistsList } from '../test/fixtures'
import {
  ApiError,
  ValidationErrors,
  apiFetch,
  apiUrl,
  deriveApiBase,
  getQueue,
  getStatsHistory,
  getStatsSummary,
  getMaCredential,
  getMaStatus,
  getSurprise,
  getWhoami,
  listPlayers,
  maLoginUrl,
  playOn,
  playerCmd,
  postMaDisconnect,
} from './api'
import type {
  MaCredential,
  MaStatus,
  PlayResponseBody,
  PlayerInfo,
  PlaylistOut,
  QueueSnapshotMirror,
  StatsHistoryRow,
  StatsSummary,
  SurpriseRow,
  Whoami,
} from './types'

const IDENTITY_HEADERS = [
  'x-remote-user-id',
  'x-remote-user-name',
  'x-remote-user-display-name',
  'authorization',
]

// U4 fixtures (inline per the step brief — the shared fixtures file is
// untouched): captured GET /players and POST play bodies, typed against the
// mirrored U2 shapes so tsc pins the fixture against the mirror itself.
const PLAYERS_FIXTURE: PlayerInfo[] = [
  { player_id: 'kitchen-speaker', name: 'Kitchen Speaker', available: true, powered: true },
  { player_id: 'bedroom-speaker', name: 'Bedroom Speaker', available: false, powered: false },
]

const PLAY_BODY_FIXTURE: PlayResponseBody = {
  selector: 'track_id=7',
  playlist: null,
  generated_at: '2026-10-31T10:15:00Z',
  items: [
    {
      track: { id: 7, provider: 'spotify--s', provider_item_id: 'trk-7', title: 'Song' },
      provider: 'spotify--s',
      provider_item_id: 'trk-7',
      stream_url: null,
      duration: 213,
      artwork_url: 'https://ma.test/artwork/trk-7',
      next_hint: {
        provider: 'spotify--s',
        provider_item_id: 'trk-8',
        uri: 'spotify://track/trk-8',
        queue_item_id: 'qi-2',
      },
      title: 'Song',
      artist: 'Artist',
      album: 'Album',
      uri: 'spotify://track/trk-7',
      queue_item_id: 'qi-1',
    },
    {
      track: null,
      provider: 'local--1',
      provider_item_id: 'trk-8',
      stream_url: null,
      duration: null,
      artwork_url: null,
      next_hint: null,
      title: null,
      artist: null,
      album: null,
      uri: 'local://track/trk-8',
      queue_item_id: 'qi-2',
    },
  ],
  queue: { queue_id: 'kitchen-speaker', state: 'playing', current_index: 0 },
}

function respondPlaybackShape(url: string): { status: number; body: unknown } {
  return url.endsWith('/playback-plan/play')
    ? { status: 200, body: PLAY_BODY_FIXTURE }
    : { status: 200, body: PLAYERS_FIXTURE }
}

// U5 fixtures (inline, same convention): captured queue responses, typed
// against the mirrored QueueOut shape so tsc pins the fixture against the
// mirror itself. Field sets verbatim from backend/app/api/playback.py
// QueueOut/QueueCurrentItem/QueueNextItem (next_item is the 3-field
// subset — backend/tests/test_playback_api.py pins the exact key sets).
const QUEUE_PLAYING_FIXTURE: QueueSnapshotMirror = {
  queue_id: 'kitchen speaker',
  state: 'playing',
  current_index: 0,
  current_item: {
    queue_item_id: 'qi-1',
    uri: 'local://track/k0',
    title: 'Song',
    artist: 'Artist',
    artwork_url: 'https://ma.test/artwork/k0',
  },
  next_item: { queue_item_id: 'qi-2', uri: 'local://track/k1', title: 'Next' },
  elapsed_time: 12.5,
}

const QUEUE_IDLE_FIXTURE: QueueSnapshotMirror = {
  queue_id: 'kitchen speaker',
  state: 'idle',
  current_index: null,
  current_item: null,
  next_item: null,
  elapsed_time: null,
}

function respondQueueShape(url: string): { status: number; body: unknown } {
  if (url.endsWith('/queue') || url.includes('/cmd/')) {
    return { status: 200, body: QUEUE_PLAYING_FIXTURE }
  }
  return respondPlaybackShape(url)
}

function setPathname(pathname: string) {
  window.history.pushState(null, '', pathname)
}

afterEach(() => {
  vi.unstubAllGlobals()
  setPathname('/')
})

// D1 table (criterion 3): the document pathname yields the API base.
describe('deriveApiBase', () => {
  it.each([
    ['/', ''],
    ['/library', ''],
    ['/api/sonduit', '/api/sonduit'],
    ['/api/sonduit/', '/api/sonduit'],
    ['/a/b/c/', '/a/b/c'],
  ])('deriveApiBase(%s) === %s', (input, expected) => {
    expect(deriveApiBase(input)).toBe(expected)
  })
})

describe('apiFetch URL composition (D1)', () => {
  it('composes apiBase + "/api" + path for the bare, prefixed and deep shapes', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))

    setPathname('/')
    await apiFetch('/providers')
    expect(calls[0]?.url).toBe('/api/providers')

    setPathname('/api/sonduit/')
    await apiFetch('/providers')
    expect(calls[1]?.url).toBe('/api/sonduit/api/providers')

    setPathname('/a/b/c')
    await apiFetch('/playlists')
    expect(calls[2]?.url).toBe('/a/b/c/api/playlists')
  })

  it('exposes the composition through apiUrl', () => {
    expect(apiUrl('/providers', '/')).toBe('/api/providers')
    expect(apiUrl('/providers', '/api/sonduit/')).toBe('/api/sonduit/api/providers')
    expect(apiUrl('/search?q=x', '/api/sonduit')).toBe('/api/sonduit/api/search?q=x')
  })
})

describe('apiFetch headers (D7)', () => {
  it('never sets an identity header across request shapes', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))

    setPathname('/')
    await apiFetch('/providers')
    setPathname('/api/sonduit/')
    await apiFetch('/playlists', { method: 'POST', body: '{}' })
    setPathname('/a/b/c/')
    await apiFetch('/search?q=x', { method: 'GET' })

    for (const call of calls) {
      const headers = new Headers((call.init.headers as HeadersInit | undefined) ?? {})
      for (const identity of IDENTITY_HEADERS) {
        expect(headers.has(identity), `${call.url} set ${identity}`).toBe(false)
      }
    }
  })
})

describe('apiFetch error parsing (frozen D7 shapes, criterion 4)', () => {
  it('parses a 404 {"error": {...}} into a typed ApiError with both fields', async () => {
    stubFetch(() => ({ status: 404, body: playlist404 }))
    const err = await apiFetch('/playlists/999').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('playlist_not_found')
    expect((err as ApiError).detail).toBe('playlist 999 not found')
  })

  it('parses a 503 ma_unavailable into a typed ApiError', async () => {
    stubFetch(() => ({ status: 503, body: ma503 }))
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('ma_unavailable')
    expect((err as ApiError).detail).toContain('connection refused')
  })

  it('parses a 502 ma_error into a typed ApiError', async () => {
    stubFetch(() => ({ status: 502, body: ma502 }))
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('ma_error')
  })

  it('parses a 400 kind error into a typed ApiError', async () => {
    stubFetch(() => ({ status: 400, body: kind400 }))
    const err = await apiFetch('/playlists', { method: 'POST' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('static_playlist_no_rules')
  })

  it('parses a 422 into ValidationErrors, preserving each entry input verbatim', async () => {
    stubFetch(() => ({ status: 422, body: grammar422 }))
    const err = await apiFetch('/playlists', { method: 'POST' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ValidationErrors)
    const detail = (err as ValidationErrors).detail
    expect(detail).toHaveLength(1)
    expect(detail[0]?.type).toBe('value_error')
    expect(detail[0]?.loc).toEqual([])
    expect(detail[0]?.msg).toContain('badop')
    // The D5 422-surfacing contract: the failing rule node survives verbatim.
    expect(detail[0]?.input).toEqual({ field: 'title', op: 'badop', value: 'x' })
  })

  it('falls back to a generic ApiError for a non-structured error body', async () => {
    const fetchMock = vi.fn(async () => new Response('boom', { status: 500 }))
    vi.stubGlobal('fetch', fetchMock)
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('http_error')
    expect((err as ApiError).detail).toContain('500')
  })
})

describe('apiFetch happy path (criterion 5)', () => {
  it('round-trips a captured GET /playlists body as the frozen PlaylistOut[]', async () => {
    stubFetch(() => ({ status: 200, body: playlistsList }))
    setPathname('/api/sonduit/')
    const list: PlaylistOut[] = await apiFetch<PlaylistOut[]>('/playlists')
    expect(list).toHaveLength(1)
    const playlist: PlaylistOut = list[0] as PlaylistOut
    expect(playlist).toEqual({
      id: 1,
      name: 'Road Trip',
      is_smart: false,
      track_count: 0,
      created_at: '2026-10-27T14:13:37.261359Z',
      updated_at: '2026-10-27T14:13:37.261359Z',
    })
  })
})

// U4 (unit 04, frozen D6 contract): URL/method/body capture for the two
// new call shapes across the bare, prefixed and deep pathnames.
describe('listPlayers/playOn request capture (U4)', () => {
  it('GETs /players under the bare, prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondPlaybackShape)

    setPathname('/')
    await listPlayers()
    setPathname('/api/sonduit/')
    await listPlayers()
    setPathname('/a/b/c')
    await listPlayers()

    expect(calls.map((call) => call.url)).toEqual([
      '/api/players',
      '/api/sonduit/api/players',
      '/a/b/c/api/players',
    ])
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
    }
  })

  it('POSTs each selector form verbatim (player_id + exactly one form)', async () => {
    const { calls } = stubFetch(respondPlaybackShape)

    setPathname('/')
    await playOn({ playlist_id: 3 }, 'kitchen-speaker')
    setPathname('/api/sonduit/')
    await playOn({ track_id: 7 }, 'kitchen-speaker')
    setPathname('/a/b/c')
    await playOn({ provider: 'spotify--s', item_id: 'trk-7' }, 'kitchen-speaker')

    expect(calls.map((call) => call.url)).toEqual([
      '/api/playback-plan/play',
      '/api/sonduit/api/playback-plan/play',
      '/a/b/c/api/playback-plan/play',
    ])
    for (const call of calls) {
      expect(call.init.method).toBe('POST')
      const headers = new Headers((call.init.headers as HeadersInit | undefined) ?? {})
      expect(headers.get('content-type')).toBe('application/json')
    }
    // Verbatim captured bodies (D6: the player plus exactly one selector form).
    expect(calls[0]?.init.body).toBe('{"player_id":"kitchen-speaker","playlist_id":3}')
    expect(calls[1]?.init.body).toBe('{"player_id":"kitchen-speaker","track_id":7}')
    expect(calls[2]?.init.body).toBe(
      '{"player_id":"kitchen-speaker","provider":"spotify--s","item_id":"trk-7"}',
    )
  })
})

// Invariant 25 pin (criterion 5), extended: the two new call shapes (GET
// and POST) across the three pathnames never set an identity header.
const U4_CALL_SHAPES = [
  { label: 'listPlayers (GET)', run: () => listPlayers() },
  { label: 'playOn (POST)', run: () => playOn({ track_id: 7 }, 'kitchen-speaker') },
]

describe('listPlayers/playOn headers (invariant 25 matrix extension)', () => {
  for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
    for (const shape of U4_CALL_SHAPES) {
      it(`never sets an identity header: ${shape.label} under ${pathname}`, async () => {
        const { calls } = stubFetch(respondPlaybackShape)
        setPathname(pathname)
        await shape.run()
        // Harness sanity: the negative below only means something if the
        // call was actually captured.
        expect(calls).toHaveLength(1)
        const headers = new Headers(
          (calls[0]?.init.headers as HeadersInit | undefined) ?? {},
        )
        for (const identity of IDENTITY_HEADERS) {
          expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
        }
      })
    }
  }
})

describe('listPlayers/playOn payload shapes (frozen U2 contract)', () => {
  it('round-trips a captured GET /players body as PlayerInfo[] field-for-field', async () => {
    stubFetch(() => ({ status: 200, body: PLAYERS_FIXTURE }))
    const players = await listPlayers()
    expect(players).toEqual(PLAYERS_FIXTURE)
    expect(players[0]).toEqual({
      player_id: 'kitchen-speaker',
      name: 'Kitchen Speaker',
      available: true,
      powered: true,
    })
    expect(players[1]).toEqual({
      player_id: 'bedroom-speaker',
      name: 'Bedroom Speaker',
      available: false,
      powered: false,
    })
  })

  it('round-trips a captured POST play body as PlayResponseBody field-for-field', async () => {
    stubFetch(() => ({ status: 200, body: PLAY_BODY_FIXTURE }))
    const body = await playOn({ track_id: 7 }, 'kitchen-speaker')
    expect(body).toEqual(PLAY_BODY_FIXTURE)
    // The plan seam's frozen nulls and the queue subset, pinned explicitly.
    expect(body.items[0]?.stream_url).toBeNull()
    expect(body.items[1]).toMatchObject({ track: null, next_hint: null })
    expect(body.queue).toEqual({ queue_id: 'kitchen-speaker', state: 'playing', current_index: 0 })
  })
})

// U5 (unit 05, frozen queue contract): URL/method/body capture for
// getQueue/playerCmd across the bare, prefixed and deep pathnames. The
// playerId carries a space — the capture pins the percent-encoding, and
// the cmd path must appear verbatim per whitelisted action, POST bodiless
// (the U2 route takes only path parameters).
const ENCODED_ID = 'kitchen%20speaker'

describe('getQueue/playerCmd request capture (U5)', () => {
  it('GETs the encoded queue path under the bare, prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondQueueShape)

    setPathname('/')
    await getQueue('kitchen speaker')
    setPathname('/api/sonduit/')
    await getQueue('kitchen speaker')
    setPathname('/a/b/c')
    await getQueue('kitchen speaker')

    expect(calls.map((call) => call.url)).toEqual([
      `/api/players/${ENCODED_ID}/queue`,
      `/api/sonduit/api/players/${ENCODED_ID}/queue`,
      `/a/b/c/api/players/${ENCODED_ID}/queue`,
    ])
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
    }
  })

  it('POSTs each whitelisted cmd verbatim, bodiless, under the prefix', async () => {
    const { calls } = stubFetch(respondQueueShape)
    setPathname('/api/sonduit/')

    await playerCmd('kitchen speaker', 'play_pause')
    await playerCmd('kitchen speaker', 'next')
    await playerCmd('kitchen speaker', 'previous')

    expect(calls.map((call) => call.url)).toEqual([
      `/api/sonduit/api/players/${ENCODED_ID}/cmd/play_pause`,
      `/api/sonduit/api/players/${ENCODED_ID}/cmd/next`,
      `/api/sonduit/api/players/${ENCODED_ID}/cmd/previous`,
    ])
    for (const call of calls) {
      expect(call.init.method).toBe('POST')
      expect(call.init.body, 'cmd POST must carry no body').toBeUndefined()
      const headers = new Headers((call.init.headers as HeadersInit | undefined) ?? {})
      expect(headers.has('content-type')).toBe(false)
    }
  })
})

// Invariant 25 pin (criterion 5), extended again: the two new queue call
// shapes (GET and POST) across the three pathnames never set an identity
// header.
const U5_CALL_SHAPES = [
  { label: 'getQueue (GET)', run: () => getQueue('kitchen speaker') },
  { label: 'playerCmd (POST)', run: () => playerCmd('kitchen speaker', 'next') },
]

describe('getQueue/playerCmd headers (invariant 25 matrix extension)', () => {
  for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
    for (const shape of U5_CALL_SHAPES) {
      it(`never sets an identity header: ${shape.label} under ${pathname}`, async () => {
        const { calls } = stubFetch(respondQueueShape)
        setPathname(pathname)
        await shape.run()
        // Harness sanity: the negative below only means something if the
        // call was actually captured.
        expect(calls).toHaveLength(1)
        const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
        for (const identity of IDENTITY_HEADERS) {
          expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
        }
      })
    }
  }
})

describe('getQueue/playerCmd payload shapes (frozen U2 contract)', () => {
  it('round-trips a captured queue body field-for-field with exact key sets', async () => {
    stubFetch(() => ({ status: 200, body: QUEUE_PLAYING_FIXTURE }))
    const snap = await getQueue('kitchen speaker')
    expect(snap).toEqual(QUEUE_PLAYING_FIXTURE)
    expect(Object.keys(snap).sort()).toEqual([
      'current_index',
      'current_item',
      'elapsed_time',
      'next_item',
      'queue_id',
      'state',
    ])
    expect(Object.keys(snap.current_item ?? {}).sort()).toEqual([
      'artist',
      'artwork_url',
      'queue_item_id',
      'title',
      'uri',
    ])
    // The next_item 3-field subset (backend/tests/test_playback_api.py).
    expect(Object.keys(snap.next_item ?? {}).sort()).toEqual(['queue_item_id', 'title', 'uri'])
  })

  it('round-trips the cmd response as the same snapshot, IDLE nulls intact', async () => {
    stubFetch(() => ({ status: 200, body: QUEUE_IDLE_FIXTURE }))
    const snap = await playerCmd('kitchen speaker', 'play_pause')
    expect(snap).toEqual(QUEUE_IDLE_FIXTURE)
    expect(snap.state).toBe('idle')
    expect(snap.current_index).toBeNull()
    expect(snap.current_item).toBeNull()
    expect(snap.next_item).toBeNull()
    expect(snap.elapsed_time).toBeNull()
  })
})

// --------------------------------------------------------------------------
// U5 (multi-user-ui-stats unit 05, frozen contract): the two additive stats
// calls. Request-shape capture across the bare/prefixed/deep pathnames plus
// the invariant-25 identity-header pin extended to cover them (the same
// matrix pattern as the U4/U5 playback calls). Fixtures inline per the step
// brief — the shared fixtures file stays untouched — and typed against the
// mirrored shapes so tsc pins fixture drift against the mirror itself.
// Shapes verbatim from backend/app/api/stats.py StatsSummaryOut/
// HistoryItemOut (backend/tests/test_stats_api.py pins the key sets).
// --------------------------------------------------------------------------

const STATS_SUMMARY_FIXTURE: StatsSummary = {
  window_days: 30,
  plays: 12,
  skips: 2,
  top_artists: [
    { name: 'Daft Punk', plays: 7 },
    { name: 'M83', plays: 4 },
  ],
  top_albums: [
    { album: 'Random Access Memories', artist: 'Daft Punk', plays: 7 },
    { album: "Hurry Up, We're Dreaming", artist: null, plays: 4 },
  ],
  top_tracks: [
    { track_id: 7, title: 'Get Lucky', artist: 'Daft Punk', album: 'RAM', plays: 5 },
    { track_id: 9, title: 'Midnight City', artist: null, album: null, plays: 4 },
  ],
}

const STATS_HISTORY_FIXTURE: StatsHistoryRow[] = [
  {
    track_id: 9,
    title: 'Midnight City',
    artist: 'M83',
    album: "Hurry Up, We're Dreaming",
    kind: 'play',
    source: 'sync',
    occurred_at: '2026-12-02T10:15:00.000000Z',
  },
  {
    track_id: 7,
    title: 'Get Lucky',
    artist: null,
    album: null,
    kind: 'skip',
    source: 'subsonic',
    occurred_at: '2026-12-01T09:00:00.000000Z',
  },
]

function respondStatsShape(url: string): { status: number; body: unknown } {
  if (url.includes('/api/stats/summary')) return { status: 200, body: STATS_SUMMARY_FIXTURE }
  if (url.includes('/api/stats/history')) return { status: 200, body: STATS_HISTORY_FIXTURE }
  return { status: 200, body: [] }
}

describe('getStatsSummary/getStatsHistory request capture (U5)', () => {
  it('GETs the summary with the chosen days under the bare, prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondStatsShape)

    setPathname('/')
    await getStatsSummary(7)
    setPathname('/api/sonduit/')
    await getStatsSummary(30)
    setPathname('/a/b/c')
    await getStatsSummary(365)

    expect(calls.map((call) => call.url)).toEqual([
      '/api/stats/summary?days=7',
      '/api/sonduit/api/stats/summary?days=30',
      '/a/b/c/api/stats/summary?days=365',
    ])
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
    }
  })

  it('GETs the history with the limit under the bare, prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondStatsShape)

    setPathname('/')
    await getStatsHistory(50)
    setPathname('/api/sonduit/')
    await getStatsHistory(50)
    setPathname('/a/b/c')
    await getStatsHistory(200)

    expect(calls.map((call) => call.url)).toEqual([
      '/api/stats/history?limit=50',
      '/api/sonduit/api/stats/history?limit=50',
      '/a/b/c/api/stats/history?limit=200',
    ])
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
    }
  })
})

// Invariant 25 pin (criterion: "the identity-header pin stays green — still
// no identity headers"), extended to the two stats call shapes across the
// three pathnames.
const U5_STATS_CALL_SHAPES = [
  { label: 'getStatsSummary (GET)', run: () => getStatsSummary(30) },
  { label: 'getStatsHistory (GET)', run: () => getStatsHistory(50) },
]

describe('getStatsSummary/getStatsHistory headers (invariant 25 matrix extension)', () => {
  for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
    for (const shape of U5_STATS_CALL_SHAPES) {
      it(`never sets an identity header: ${shape.label} under ${pathname}`, async () => {
        const { calls } = stubFetch(respondStatsShape)
        setPathname(pathname)
        await shape.run()
        // Harness sanity: the negative below only means something if the
        // call was actually captured.
        expect(calls).toHaveLength(1)
        const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
        for (const identity of IDENTITY_HEADERS) {
          expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
        }
      })
    }
  }
})

describe('getStatsSummary/getStatsHistory payload shapes (frozen U3 contract)', () => {
  it('round-trips a captured summary body field-for-field with exact key sets', async () => {
    stubFetch(() => ({ status: 200, body: STATS_SUMMARY_FIXTURE }))
    const summary = await getStatsSummary(30)
    expect(summary).toEqual(STATS_SUMMARY_FIXTURE)
    expect(Object.keys(summary).sort()).toEqual([
      'plays',
      'skips',
      'top_albums',
      'top_artists',
      'top_tracks',
      'window_days',
    ])
    expect(Object.keys(summary.top_artists[0] ?? {}).sort()).toEqual(['name', 'plays'])
    expect(Object.keys(summary.top_albums[0] ?? {}).sort()).toEqual(['album', 'artist', 'plays'])
    expect(Object.keys(summary.top_tracks[0] ?? {}).sort()).toEqual([
      'album',
      'artist',
      'plays',
      'title',
      'track_id',
    ])
    // The nullable arms round-trip as nulls, not as absent keys.
    expect(summary.top_albums[1]?.artist).toBeNull()
    expect(summary.top_tracks[1]?.artist).toBeNull()
  })

  it('round-trips a captured history array field-for-field with exact key sets', async () => {
    stubFetch(() => ({ status: 200, body: STATS_HISTORY_FIXTURE }))
    const rows = await getStatsHistory(50)
    expect(rows).toEqual(STATS_HISTORY_FIXTURE)
    expect(rows).toHaveLength(2)
    // No artwork_url on the shipped projection (human decision 2026-12-02
    // on #49): the key set is exactly HistoryItemOut's seven fields.
    for (const row of rows) {
      expect(Object.keys(row).sort()).toEqual([
        'album',
        'artist',
        'kind',
        'occurred_at',
        'source',
        'title',
        'track_id',
      ])
    }
    expect(rows[0]?.kind).toBe('play')
    expect(rows[1]?.kind).toBe('skip')
  })
})

// --------------------------------------------------------------------------
// U6 (multi-user-ui-stats unit 06, frozen contract): the two additive calls.
// The invariant-25 pin is EXTENDED (not replaced) to cover them, and the
// whoami arm is the load-bearing one: the chip it feeds DISPLAYS an identity,
// so the pin asserts the whoami call sets no identity header across all three
// pathnames. Fixtures inline per the step brief; typed against the mirrors so
// tsc pins fixture drift against the mirror itself. Shapes verbatim from
// backend/app/api/whoami.py WhoamiOut and app/api/surprise.py SurpriseOut.
// --------------------------------------------------------------------------

const WHOAMI_FIXTURE: Whoami = {
  user_id: '01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13',
  display_name: 'Marlene',
  is_default: false,
}

function surpriseRow(n: number): SurpriseRow {
  return {
    id: n,
    provider: 'local--1',
    provider_item_id: `seed-${n}`,
    title: `Track ${n}`,
    artist: n % 2 === 0 ? null : 'Ann',
    album: null,
    duration: 60 + n,
    artwork_url: null,
    play_count: n,
    skip_count: 0,
    rating: 0,
    date_added: '2026-12-01T00:00:00+00:00',
    last_played: null,
    last_skipped: null,
    score: 0.5 - n / 100,
  }
}

const SURPRISE_FIXTURE = { items: [surpriseRow(1), surpriseRow(2)], seed: 42 }

function respondU6Shape(url: string): { status: number; body: unknown } {
  if (url.includes('/api/whoami')) return { status: 200, body: WHOAMI_FIXTURE }
  if (url.includes('/api/library/surprise')) return { status: 200, body: SURPRISE_FIXTURE }
  return { status: 200, body: [] }
}

describe('getWhoami request capture (U6)', () => {
  it('GETs /api/whoami under the bare, prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondU6Shape)

    setPathname('/')
    await getWhoami()
    setPathname('/api/sonduit/')
    await getWhoami()
    setPathname('/a/b/c')
    await getWhoami()

    expect(calls.map((call) => call.url)).toEqual([
      '/api/whoami',
      '/api/sonduit/api/whoami',
      '/a/b/c/api/whoami',
    ])
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
    }
  })

  it('round-trips a captured whoami body with the exact three-key set', async () => {
    stubFetch(() => ({ status: 200, body: WHOAMI_FIXTURE }))
    const whoami = await getWhoami()
    expect(whoami).toEqual(WHOAMI_FIXTURE)
    // The frozen shape: no email, no username, no token smuggled through.
    expect(Object.keys(whoami).sort()).toEqual(['display_name', 'is_default', 'user_id'])
  })

  it('round-trips the null display_name arm as null, not as an absent key', async () => {
    stubFetch(() => ({ status: 200, body: { ...WHOAMI_FIXTURE, display_name: null } }))
    const whoami = await getWhoami()
    expect(whoami.display_name).toBeNull()
    expect('display_name' in whoami).toBe(true)
  })
})

describe('getSurprise request capture (U6)', () => {
  it('GETs the draw with limit only when no seed is pinned', async () => {
    const { calls } = stubFetch(respondU6Shape)
    setPathname('/')
    await getSurprise(10)
    expect(calls[0]?.url).toBe('/api/library/surprise?limit=10')
    // No `seed=` at all in the unseeded arm — an empty value would be a different
    // request than the server's entropy arm (and a 422 on a StrictInt).
    expect(calls[0]?.url).not.toContain('seed')
  })

  it('forwards the pinned seed and composes under the prefixed and deep pathnames', async () => {
    const { calls } = stubFetch(respondU6Shape)
    setPathname('/')
    await getSurprise(10, 42)
    setPathname('/api/sonduit/')
    await getSurprise(10, 42)
    setPathname('/a/b/c')
    await getSurprise(3, 0)

    expect(calls.map((call) => call.url)).toEqual([
      '/api/library/surprise?limit=10&seed=42',
      '/api/sonduit/api/library/surprise?limit=10&seed=42',
      '/a/b/c/api/library/surprise?limit=3&seed=0',
    ])
    // seed=0 is a real seed, not "absent" — `undefined` is the only absent arm.
    expect(calls[2]?.url).toContain('seed=0')
  })

  it('round-trips a captured draw body: TrackOut rows plus score, and the echoed seed', async () => {
    stubFetch(() => ({ status: 200, body: SURPRISE_FIXTURE }))
    const draw = await getSurprise(10, 42)
    expect(draw).toEqual(SURPRISE_FIXTURE)
    expect(draw.seed).toBe(42)
    expect(Object.keys(draw).sort()).toEqual(['items', 'seed'])
    // A drawn row is a TrackOut row plus the raw score (U4's shape pin makes the
    // Library's VirtualTable/TrackContextMenu reuse contractual).
    for (const row of draw.items) {
      expect(Object.keys(row).sort()).toEqual([
        'album',
        'artist',
        'artwork_url',
        'date_added',
        'duration',
        'id',
        'last_played',
        'last_skipped',
        'play_count',
        'provider',
        'provider_item_id',
        'rating',
        'score',
        'skip_count',
        'title',
      ])
    }
  })

  it('round-trips the unseeded arm with seed: null', async () => {
    stubFetch(() => ({ status: 200, body: { items: [], seed: null } }))
    const draw = await getSurprise(10)
    expect(draw.seed).toBeNull()
    expect(draw.items).toEqual([])
  })
})

// Invariant 25 pin (criterion 1: "the invariant-25 suite stays green UNMODIFIED
// plus the extended pin"), extended to the two U6 call shapes across the three
// pathnames. The whoami shape is the one that matters most: it is the call whose
// RESPONSE is an identity, so the temptation to send one is highest here.
const U6_CALL_SHAPES = [
  { label: 'getWhoami (GET)', run: () => getWhoami() },
  { label: 'getSurprise (GET)', run: () => getSurprise(10, 42) },
]

describe('getWhoami/getSurprise headers (invariant 25 matrix extension)', () => {
  for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
    for (const shape of U6_CALL_SHAPES) {
      it(`never sets an identity header: ${shape.label} under ${pathname}`, async () => {
        const { calls } = stubFetch(respondU6Shape)
        setPathname(pathname)
        await shape.run()
        // Harness sanity (AGENTS.md two-claim rule): the negative below only
        // means something if the call was actually captured.
        expect(calls).toHaveLength(1)
        const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
        for (const identity of IDENTITY_HEADERS) {
          expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
        }
      })
    }
  }
})

// ---------------------------------------------------------------------------
// App-distribution U04: the GET /api/ma/status call shape. The two ingress
// shapes are pinned here — the completion criterion names this file's pattern
// ("both ingress shapes tested like lib/api.test.ts does") — because this is the
// only place the URL composition is observable; StatusView.test.tsx pins the
// render, not the prefix. Appended; the pins above are UNMODIFIED.
// ---------------------------------------------------------------------------

const MA_STATUS_FIXTURE: MaStatus = {
  token_present: false,
  token_source: 'none',
  base_url: 'http://homeassistant:2291',
  stream_base_url: null,
  needs_reauth: false,
}

function respondMaStatus(url: string): { status: number; body: unknown } {
  if (url.includes('/api/ma/status')) return { status: 200, body: MA_STATUS_FIXTURE }
  return { status: 200, body: [] }
}

describe('getMaStatus request capture (app-distribution U04)', () => {
  it('GETs /api/ma/status under the bare, prefixed and deep pathnames (invariant 14)', async () => {
    const { calls } = stubFetch(respondMaStatus)

    setPathname('/')
    await getMaStatus()
    setPathname('/api/sonduit/')
    await getMaStatus()
    setPathname('/a/b/c')
    await getMaStatus()

    expect(calls.map((call) => call.url)).toEqual([
      '/api/ma/status',
      '/api/sonduit/api/ma/status',
      '/a/b/c/api/ma/status',
    ])
    // No request body, no method override: a plain GET on the frozen path.
    for (const call of calls) {
      expect(call.init.method ?? 'GET').toBe('GET')
      expect(call.init.body ?? null).toBeNull()
    }
  })

  it('exposes the composition through apiUrl in both shapes', () => {
    expect(apiUrl('/ma/status', '/')).toBe('/api/ma/status')
    expect(apiUrl('/ma/status', '/api/sonduit/')).toBe('/api/sonduit/api/ma/status')
  })

  it('round-trips the frozen body, token value nowhere', async () => {
    stubFetch(respondMaStatus)
    const status = await getMaStatus()
    expect(status).toEqual(MA_STATUS_FIXTURE)
    // U05 added needs_reauth; the key set is pinned so a fifth field cannot appear
    // without being named here (the backend's published-schema pin is its twin).
    expect(Object.keys(status).sort()).toEqual([
      'base_url',
      'needs_reauth',
      'stream_base_url',
      'token_present',
      'token_source',
    ])
  })

  it('never sets an identity header, bare or prefixed (invariant 25)', async () => {
    for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
      const { calls } = stubFetch(respondMaStatus)
      setPathname(pathname)
      await getMaStatus()
      // Harness sanity: the negative below only means something if the call
      // was actually captured.
      expect(calls).toHaveLength(1)
      const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
      for (const identity of IDENTITY_HEADERS) {
        expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
      }
    }
  })

  it('surfaces a structured error so the view can show its error arm', async () => {
    stubFetch(() => ({
      status: 503,
      body: { error: { type: 'ma_unavailable', detail: 'connection refused' } },
    }))
    const err = await getMaStatus().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('ma_unavailable')
  })
})

// ---------------------------------------------------------------------------
// App-distribution U05: the sign-in routes' request shapes. Same discipline as
// the U04 block above — this is the only place the URL composition of the
// Connect/Connected surface is observable, and the criterion names this file's
// pattern ("the api lib call is covered for both ingress shapes the way
// lib/api.test.ts does"). Appended; the pins above are UNMODIFIED.
// ---------------------------------------------------------------------------

const MA_CREDENTIAL_FIXTURE: MaCredential = {
  connected: true,
  created_at: '2026-12-05T09:00:00.000000Z',
}

function respondMaAuth(url: string): StubResponse {
  if (url.includes('/api/ma/auth/credential')) return { status: 200, body: MA_CREDENTIAL_FIXTURE }
  if (url.includes('/api/ma/auth/disconnect')) return { status: 200, body: { disconnected: true } }
  return { status: 200, body: [] }
}

describe('MA sign-in calls (app-distribution U05)', () => {
  it('maLoginUrl composes apiUrl(\'/ma/auth/login\') in both ingress shapes', () => {
    expect(maLoginUrl('/')).toBe('/api/ma/auth/login')
    expect(maLoginUrl('/api/sonduit/')).toBe('/api/sonduit/api/ma/auth/login')
    expect(maLoginUrl('/a/b/c')).toBe('/a/b/c/api/ma/auth/login')
  })

  it('getMaCredential GETs /api/ma/auth/credential in both shapes, headerless', async () => {
    for (const pathname of ['/', '/api/sonduit/', '/a/b/c/']) {
      const { calls } = stubFetch(respondMaAuth)
      setPathname(pathname)
      const credential = await getMaCredential()
      expect(credential).toEqual(MA_CREDENTIAL_FIXTURE)
      expect(calls).toHaveLength(1)
      expect(calls[0]?.url).toContain('/api/ma/auth/credential')
      expect(calls[0]?.init.method ?? 'GET').toBe('GET')
      const headers = new Headers((calls[0]?.init.headers as HeadersInit | undefined) ?? {})
      for (const identity of IDENTITY_HEADERS) {
        expect(headers.has(identity), `${calls[0]?.url} set ${identity}`).toBe(false)
      }
    }
  })

  it('postMaDisconnect POSTs /api/ma/auth/disconnect and answers the frozen body', async () => {
    const { calls } = stubFetch(respondMaAuth)
    setPathname('/api/sonduit/')
    expect(await postMaDisconnect()).toEqual({ disconnected: true })
    expect(calls.map((call) => call.url)).toEqual(['/api/sonduit/api/ma/auth/disconnect'])
    expect(calls[0]?.init.method).toBe('POST')
    // A POST with no body: the route takes no parameters (and no token value is
    // ever sent — the row is identified by being the only row).
    expect(calls[0]?.init.body ?? null).toBeNull()
  })

  it('the credential body carries no token value and no fifth key', async () => {
    stubFetch(respondMaAuth)
    const credential = await getMaCredential()
    expect(Object.keys(credential).sort()).toEqual(['connected', 'created_at'])
  })
})
