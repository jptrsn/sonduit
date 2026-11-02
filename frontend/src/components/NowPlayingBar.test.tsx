// NowPlayingBar (unit 05 step 2, criteria 2/3 + 6): the fixed-bottom bar —
// renders ONLY a true observation (item row when playing/paused; NOTHING
// on IDLE/null item/no player — the bar never lies), the three whitelisted
// controls (play_pause/next/previous ONLY, vitest fetch spy on URL), the
// snapshot rendered from the POST RESPONSE (not optimistically), in-flight
// single-POST, and the error path (inline Alert + Retry, controls
// disabled — the LibraryView convention).
//
// Invariant 28 grep-pin (criterion 6) is asserted as a REAL test below
// (fs-read of both sources), not just this comment: NowPlayingBar.tsx and
// useQueuePoll.ts must contain no event-channel code — no `sonduit:`
// string, no dispatchEvent, no window listener outside comments.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import NowPlayingBar from './NowPlayingBar'
import PlayerPickerDialog from './PlayerPickerDialog'
// Criterion 6 grep-pin: the two sources as raw text (vite ?raw) — the
// assertion below is a REAL check on the shipped code, not a comment.
import nowPlayingBarSource from './NowPlayingBar.tsx?raw'
import useQueuePollSource from '../lib/useQueuePoll.ts?raw'
import { getPlayerId, __resetForTests } from '../lib/playbackSession'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { ma502 } from '../test/fixtures'
import type { QueueCurrentItem, QueueSnapshotMirror } from '../lib/types'

const PLAYER = 'kitchen-speaker'
const QUEUE_URL = `/api/players/${PLAYER}/queue`
const CMD_PREFIX = `/api/players/${PLAYER}/cmd/`

const ITEM: QueueCurrentItem = {
  queue_item_id: 'qi-1',
  uri: 'local://track/k0',
  title: 'Midnight City',
  artist: 'M83',
  artwork_url: 'https://ma.example/art/1.png',
}

const PLAYING: QueueSnapshotMirror = {
  queue_id: 'q-1',
  state: 'playing',
  current_index: 0,
  current_item: ITEM,
  next_item: { queue_item_id: 'qi-2', uri: 'local://track/k1', title: 'Other' },
  elapsed_time: 3.5,
}

// REAL wire value (review F1): the backend emits lowercase 'idle'
// (backend/app/playback/session.py never-played shape, pinned by
// backend/tests/test_playback_api.py and the MA mock ma_fixtures.py) —
// this fixture mirrors the WIRE, not the unit spec text's 'IDLE'.
const IDLE: QueueSnapshotMirror = {
  queue_id: 'q-1',
  state: 'idle',
  current_index: null,
  current_item: null,
  next_item: null,
  elapsed_time: null,
}

interface BarStubOptions {
  queue?: (callIndex: number) => StubResponse
  cmd?: StubResponse
}

function stubBar(opts: BarStubOptions = {}) {
  const { calls } = stubFetch((url, callIndex) => {
    const method = calls[callIndex]?.init.method ?? 'GET'
    if (url === QUEUE_URL && method === 'GET') {
      return opts.queue ? opts.queue(callIndex) : { status: 200, body: PLAYING }
    }
    if (url.startsWith(CMD_PREFIX) && method === 'POST') {
      return opts.cmd ?? { status: 200, body: PLAYING }
    }
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  const posts = () => calls.filter((call) => call.init.method === 'POST')
  const gets = () => calls.filter((call) => (call.init.method ?? 'GET') === 'GET')
  return { calls, posts, gets }
}

function renderBar(playerId: string | null) {
  return render(
    <ThemeProvider theme={createTheme()}>
      <NowPlayingBar playerId={playerId} />
    </ThemeProvider>,
  )
}

const bar = () => screen.getByTestId('now-playing-bar')
const control = (name: 'Play/Pause' | 'Next' | 'Previous') =>
  within(bar()).getByRole('button', { name })
const playPauseIconTitle = () =>
  control('Play/Pause').querySelector('svg title')?.textContent ?? null

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  __resetForTests()
})

describe('NowPlayingBar — render states (criterion 2)', () => {
  it('playing snapshot → bar with title, artist, exact artwork src, Pause icon', async () => {
    stubBar()
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    expect(bar()).toHaveTextContent('Midnight City')
    expect(bar()).toHaveTextContent('M83')
    expect(within(bar()).getByTestId('artwork-img')).toHaveAttribute('src', ITEM.artwork_url)
    expect(playPauseIconTitle()).toBe('Pause')
  })

  it('NULL artist renders the em-dash (the LibraryView convention)', async () => {
    stubBar({
      queue: () => ({ status: 200, body: { ...PLAYING, current_item: { ...ITEM, artist: null } } }),
    })
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    expect(within(bar()).getByText('—')).toBeInTheDocument()
  })

  it('state "paused" → Play icon', async () => {
    stubBar({ queue: () => ({ status: 200, body: { ...PLAYING, state: 'paused' } }) })
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    expect(playPauseIconTitle()).toBe('Play')
  })

  it('IDLE + null item → NO bar at all, though the queue WAS polled', async () => {
    const { gets } = stubBar({ queue: () => ({ status: 200, body: IDLE }) })
    renderBar(PLAYER)
    await waitFor(() => expect(gets()).toHaveLength(1))
    expect(screen.queryByTestId('now-playing-bar')).toBeNull()
  })

  it('wire "idle" with a NON-NULL current_item → NO bar — the guard IS the hider', async () => {
    // Review F1 pin: the body is the PLAYING snapshot with ONLY `state`
    // flipped to the wire's lowercase 'idle' — current_item/next_item/
    // elapsed fully populated, so only the IDLE guard can hide the bar
    // (a case-sensitive check would render it). Two-claim discipline IN
    // TEST: the identical snapshot minus the 'idle' flip must render.
    let body: QueueSnapshotMirror = { ...PLAYING, state: 'idle' }
    const { gets } = stubBar({ queue: () => ({ status: 200, body }) })
    renderBar(PLAYER)
    await waitFor(() => expect(gets()).toHaveLength(1))
    expect(screen.queryByTestId('now-playing-bar')).toBeNull()
    cleanup()
    body = PLAYING
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toHaveTextContent('Midnight City'))
  })

  it('null current_item (non-IDLE) → NO bar (never lies)', async () => {
    stubBar({
      queue: () => ({ status: 200, body: { ...PLAYING, state: 'paused', current_item: null } }),
    })
    renderBar(PLAYER)
    await waitFor(() => expect(screen.queryByTestId('now-playing-bar')).toBeNull())
    expect(screen.queryByTestId('now-playing-bar')).toBeNull()
  })

  it('playerId null → no bar AND no getQueue call', async () => {
    const { calls } = stubBar()
    renderBar(null)
    await Promise.resolve()
    expect(screen.queryByTestId('now-playing-bar')).toBeNull()
    expect(calls).toHaveLength(0)
  })
})

describe('NowPlayingBar — controls hit only the whitelist (criterion 3)', () => {
  const WHITELIST = new Set(['play_pause', 'next', 'previous'])

  it('each control POSTs exactly one /cmd/{action}; the cmd set across all three is EXACTLY the whitelist and nothing else is ever requested', async () => {
    const { calls, posts, gets } = stubBar()
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    await userEvent.click(control('Next'))
    await waitFor(() => expect(posts()).toHaveLength(1))
    await userEvent.click(control('Previous'))
    await waitFor(() => expect(posts()).toHaveLength(2))
    await userEvent.click(control('Play/Pause'))
    await waitFor(() => expect(posts()).toHaveLength(3))
    const actions = posts().map((call) => call.url.slice(CMD_PREFIX.length))
    expect(actions).toEqual(['next', 'previous', 'play_pause'])
    expect(new Set(actions)).toEqual(WHITELIST)
    expect(actions.every((action) => WHITELIST.has(action))).toBe(true)
    // Every GET is the queue poll — no other path is ever touched.
    expect(gets().every((call) => call.url === QUEUE_URL)).toBe(true)
    expect(calls.every((call) => call.url === QUEUE_URL || call.url.startsWith(CMD_PREFIX))).toBe(
      true,
    )
  })

  it('no-error playing state → the bar holds EXACTLY 3 buttons (the whitelist IS the surface)', async () => {
    // Review F4 structural pin: the whitelist is the ENTIRE control
    // surface — an unclicked 4th control cannot hide inside the bar
    // (the per-click URL spy above can only bound what gets clicked).
    stubBar()
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    expect(within(bar()).getAllByRole('button')).toHaveLength(3)
  })

  it('the bar re-renders from the POST RESPONSE, not optimistically and not poll-only', async () => {
    const responded = {
      ...PLAYING,
      current_item: { ...ITEM, title: 'Around the World', artist: 'Daft Punk' },
    }
    stubBar({ cmd: { status: 200, body: responded } })
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toHaveTextContent('Midnight City'))
    await userEvent.click(control('Next'))
    await waitFor(() => expect(bar()).toHaveTextContent('Around the World'))
    expect(bar()).toHaveTextContent('Daft Punk')
    expect(bar()).not.toHaveTextContent('Midnight City')
  })

  it('double-click while a command is in flight → ONE POST (ref guard)', async () => {
    const posts: Array<{ url: string }> = []
    const resolvers: Array<(response: Response) => void> = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.startsWith(CMD_PREFIX)) {
        posts.push({ url })
        return new Promise<Response>((resolve) => {
          resolvers.push(resolve)
        })
      }
      return new Response(JSON.stringify(PLAYING), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    // Two synchronous activations: the re-render-driven disable has not
    // landed yet, so only the ref guard can collapse them (the picker's
    // frozen single-POST pattern).
    fireEvent.click(control('Next'))
    fireEvent.click(control('Next'))
    expect(posts).toHaveLength(1)
    await act(async () => {
      resolvers[0]?.(
        new Response(JSON.stringify(PLAYING), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      )
    })
    await waitFor(() => expect(control('Next')).toBeEnabled())
    expect(posts).toHaveLength(1)
  })
})

describe('NowPlayingBar — error path (criterion 3)', () => {
  it('a 404 player_not_found on a command → Alert shows the detail, controls disabled, Retry re-fetches and re-enables', async () => {
    const { gets, posts } = stubBar({
      cmd: {
        status: 404,
        body: { error: { type: 'player_not_found', detail: 'player ghost not found' } },
      },
    })
    renderBar(PLAYER)
    await waitFor(() => expect(bar()).toBeInTheDocument())
    await userEvent.click(control('Next'))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardError')
    expect(alert).toHaveTextContent('player ghost not found')
    // IconButton is a native <button> — disabled renders as the attribute
    // (aria-disabled is the div-based ListItemButton's form).
    expect(within(bar()).getByRole('button', { name: 'Next' })).toBeDisabled()
    expect(within(bar()).getByRole('button', { name: 'Previous' })).toBeDisabled()
    fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    // Retry re-issued the queue poll (last-good kept during the error) and
    // the controls work again — a further Next lands.
    expect(gets().length).toBeGreaterThan(1)
    await userEvent.click(control('Next'))
    await waitFor(() => expect(posts()).toHaveLength(2))
  })

  it('a poll failure (getQueue rejects) → Alert + Retry; Retry success renders the row', async () => {
    const { gets } = stubBar({
      queue: (callIndex) =>
        callIndex === 0 ? { status: 502, body: ma502 } : { status: 200, body: PLAYING },
    })
    renderBar(PLAYER)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(ma502.error.detail)
    fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(bar()).toHaveTextContent('Midnight City'))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(gets()).toHaveLength(2)
  })
})

describe('NowPlayingBar — playerId A→B drops A immediately (review F2)', () => {
  const PLAYER_B = 'bedroom-speaker'
  const QUEUE_URL_B = `/api/players/${PLAYER_B}/queue`
  const PLAYING_B: QueueSnapshotMirror = {
    queue_id: 'q-2',
    state: 'playing',
    current_index: 0,
    current_item: {
      queue_item_id: 'qi-9',
      uri: 'local://track/b0',
      title: 'Bedrock Anthem',
      artist: 'Weird Al',
      artwork_url: null,
    },
    next_item: null,
    elapsed_time: null,
  }

  const jsonResponse = (body: unknown): Response =>
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    })

  it('switch A→B while A holds a last-good snapshot → bar ABSENT immediately (B still in flight) → then B renders', async () => {
    // The F2 harm pinned at the component level: with the hook's old
    // keep-on-change behaviour the bar would keep showing A's "Midnight
    // City" (A's last-good) while its controls POST to B — a lie about
    // B — until B's first response lands. B's poll is held DEFERRED
    // throughout the absence assertion, so "immediately" is proven
    // before any B data exists. Two-claim discipline: the bar is seen
    // showing A before the switch and B after it; B's GET is on the wire.
    const queueGets: string[] = []
    let resolveB: ((response: Response) => void) | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        if (url === QUEUE_URL) {
          queueGets.push(url)
          return jsonResponse(PLAYING)
        }
        if (url === QUEUE_URL_B) {
          queueGets.push(url)
          return new Promise<Response>((resolve) => {
            resolveB = resolve
          })
        }
        return new Response(JSON.stringify({ error: { type: 'not_found', detail: url } }), {
          status: 404,
          headers: { 'content-type': 'application/json' },
        })
      }),
    )
    const view = render(
      <ThemeProvider theme={createTheme()}>
        <NowPlayingBar playerId={PLAYER} />
      </ThemeProvider>,
    )
    await waitFor(() => expect(bar()).toHaveTextContent('Midnight City'))

    view.rerender(
      <ThemeProvider theme={createTheme()}>
        <NowPlayingBar playerId={PLAYER_B} />
      </ThemeProvider>,
    )
    await waitFor(() => expect(queueGets).toContain(QUEUE_URL_B))
    expect(resolveB, "B's poll is still in flight").toBeDefined()
    expect(screen.queryByTestId('now-playing-bar')).toBeNull()

    await act(async () => {
      resolveB?.(jsonResponse(PLAYING_B))
    })
    await waitFor(() => expect(bar()).toHaveTextContent('Bedrock Anthem'))
  })
})

describe('NowPlayingBar — invariant 28 grep-pin (criterion 6)', () => {
  const sources: Array<[string, string]> = [
    ['NowPlayingBar.tsx', nowPlayingBarSource],
    ['useQueuePoll.ts', useQueuePollSource],
  ]
  it.each(sources)('%s contains no event-channel code outside comments', (_name, source) => {
    const code = source
      .split('\n')
      .filter((line) => !line.trim().startsWith('//'))
      .join('\n')
    expect(code).not.toContain('sonduit:')
    expect(code).not.toContain('dispatchEvent')
    expect(code).not.toMatch(/window\s*\.\s*addEventListener/)
    expect(code).not.toMatch(/new\s+CustomEvent/)
  })
})

describe('session seam — successful playOn writes playbackSession', () => {
  it('PlayerPickerDialog success → getPlayerId() holds the player id', async () => {
    __resetForTests()
    const { calls: pickerCalls } = stubFetch((url, callIndex) => {
      const method = pickerCalls[callIndex]?.init.method ?? 'GET'
      return method === 'GET' && url === '/api/players'
        ? {
            status: 200,
            body: [{ player_id: PLAYER, name: 'Kitchen', available: true, powered: true }],
          }
        : {
            status: 200,
            body: {
              selector: 'playlist',
              playlist: null,
              generated_at: '2026-10-27T14:13:37.261359Z',
              items: [],
              queue: { queue_id: 'q-1', state: 'playing', current_index: 0 },
            },
          }
    })
    // calls[callIndex] is pushed before respond runs (the picker suite's
    // own method-disambiguation pattern).
    render(
      <ThemeProvider theme={createTheme()}>
        <PlayerPickerDialog open onClose={() => {}} selector={{ playlist_id: 5 }} />
      </ThemeProvider>,
    )
    await screen.findByText('Kitchen')
    await userEvent.click(screen.getByRole('button', { name: 'Kitchen' }))
    await waitFor(() => expect(getPlayerId()).toBe(PLAYER))
  })
})
