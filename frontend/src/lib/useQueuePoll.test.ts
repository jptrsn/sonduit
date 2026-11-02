// useQueuePoll (unit 05, criterion 1) — fake-timer suite.
//
// Invariant 28 grep-pin: useQueuePoll.ts is NOT an event channel — it
// contains no `sonduit:*` publish/subscribe (it imports only getQueue from
// ./api; review-checked, per the unit spec's criterion).
//
// The rate tests advance by the IMPORTED POLL_INTERVAL_MS constant (never
// a re-typed 5000): the -1/+1 boundary pins the hook to the export the bar
// will share — any other interval in the hook fails the boundary.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, renderHook } from '@testing-library/react'
import { POLL_INTERVAL_MS, useQueuePoll } from './useQueuePoll'
import { ApiError } from './api'
import type { QueueSnapshotMirror } from './types'
import { ma502 } from '../test/fixtures'

function queueFixture(queueId: string, title: string): QueueSnapshotMirror {
  return {
    queue_id: queueId,
    state: 'playing',
    current_index: 0,
    current_item: {
      queue_item_id: 'qi-1',
      uri: 'local://track/k0',
      title,
      artist: 'Artist',
      artwork_url: null,
    },
    next_item: { queue_item_id: 'qi-2', uri: 'local://track/k1', title: 'Next' },
    elapsed_time: 12.5,
  }
}

const SNAP_A = queueFixture('kitchen-speaker', 'Song A')
const SNAP_B = queueFixture('bedroom-speaker', 'Song B')

interface JsonResponse {
  status: number
  body: unknown
}

type Plan = JsonResponse | 'defer'

function makeResponse(plan: JsonResponse): Response {
  return new Response(JSON.stringify(plan.body), {
    status: plan.status,
    headers: { 'content-type': 'application/json' },
  })
}

function stubQueue(plan: Plan) {
  const urls: string[] = []
  const deferred: ((plan: JsonResponse) => void)[] = []
  let next: Plan = plan
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    urls.push(String(input))
    if (next === 'defer') {
      return new Promise<Response>((resolve) => {
        deferred.push((p) => resolve(makeResponse(p)))
      })
    }
    return makeResponse(next)
  })
  vi.stubGlobal('fetch', fetchMock)
  return {
    urls,
    fetchMock,
    setNext(p: Plan) {
      next = p
    },
    releaseOne(p: JsonResponse) {
      const resolve = deferred.shift()
      expect(resolve, 'a deferred call was pending').toBeDefined()
      resolve?.(p)
    },
  }
}

let visibility: DocumentVisibilityState = 'visible'

function setVisibility(state: DocumentVisibilityState) {
  visibility = state
  act(() => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
}

async function flush() {
  await act(async () => {})
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

function renderPoll(playerId: string | null) {
  return renderHook(({ id }: { id: string | null }) => useQueuePoll(id), {
    initialProps: { id: playerId },
  })
}

beforeEach(() => {
  vi.useFakeTimers()
  visibility = 'visible'
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => visibility,
  })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  delete (document as Partial<{ visibilityState: unknown }>).visibilityState
})

describe('POLL_INTERVAL_MS', () => {
  it('is exactly 5000 — the constant the bar imports, never re-typed', () => {
    expect(POLL_INTERVAL_MS).toBe(5000)
  })
})

describe('polling rate while visible', () => {
  it('fetches once on mount and then exactly one getQueue per POLL_INTERVAL_MS', async () => {
    const { urls, fetchMock } = stubQueue({ status: 200, body: SNAP_A })
    const { result } = renderPoll('kitchen-speaker')
    await flush()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(urls[0]).toBe('/api/players/kitchen-speaker/queue')
    expect(result.current.snapshot).toEqual(SNAP_A)
    expect(result.current.error).toBeNull()

    await advance(POLL_INTERVAL_MS - 1)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    await advance(1)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    await advance(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(3)
    await advance(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })
})

describe('visibility', () => {
  it('issues nothing while hidden (mounted hidden) and one immediate on the visible return', async () => {
    visibility = 'hidden'
    const { fetchMock } = stubQueue({ status: 200, body: SNAP_A })
    renderPoll('kitchen-speaker')
    await flush()
    await advance(3 * POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(0)

    setVisibility('visible')
    await flush()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    await advance(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('stops entirely on hidden (no new requests) and refetches immediately on the return', async () => {
    const { fetchMock } = stubQueue({ status: 200, body: SNAP_A })
    renderPoll('kitchen-speaker')
    await flush()
    await advance(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(2)

    setVisibility('hidden')
    await advance(3 * POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(2)

    setVisibility('visible')
    await flush()
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })
})

describe('in-flight dedupe', () => {
  it('skips ticks landing mid-flight instead of piling up', async () => {
    const stub = stubQueue('defer')
    renderPoll('kitchen-speaker')
    await flush()
    expect(stub.fetchMock).toHaveBeenCalledTimes(1)

    await advance(2 * POLL_INTERVAL_MS)
    expect(stub.fetchMock).toHaveBeenCalledTimes(1)

    stub.releaseOne({ status: 200, body: SNAP_A })
    await flush()
    expect(stub.fetchMock).toHaveBeenCalledTimes(1)

    await advance(POLL_INTERVAL_MS)
    expect(stub.fetchMock).toHaveBeenCalledTimes(2)
  })
})

describe('unmount cleanup', () => {
  it('leaves no interval behind — advancing timers after unmount issues nothing', async () => {
    const { fetchMock } = stubQueue({ status: 200, body: SNAP_A })
    const { unmount } = renderPoll('kitchen-speaker')
    await flush()
    await advance(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(2)

    unmount()
    await advance(3 * POLL_INTERVAL_MS)
    setVisibility('hidden')
    setVisibility('visible')
    await flush()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})

describe('playerId lifecycle', () => {
  it('polls nothing while null, starts immediately on set, clears back on null', async () => {
    const { fetchMock } = stubQueue({ status: 200, body: SNAP_A })
    const { rerender, result } = renderPoll(null)
    await flush()
    await advance(3 * POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(0)
    expect(result.current.snapshot).toBeNull()
    expect(result.current.error).toBeNull()

    rerender({ id: 'kitchen-speaker' })
    await flush()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(result.current.snapshot).toEqual(SNAP_A)

    rerender({ id: null })
    await flush()
    expect(result.current.snapshot).toBeNull()
    expect(result.current.error).toBeNull()
    await advance(3 * POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('discards an in-flight response from a superseded playerId (never lies)', async () => {
    const stub = stubQueue('defer')
    const { rerender, result } = renderPoll('kitchen-speaker')
    await flush()
    rerender({ id: 'bedroom-speaker' })
    await flush()
    expect(stub.fetchMock).toHaveBeenCalledTimes(2)
    expect(stub.urls[0]).toBe('/api/players/kitchen-speaker/queue')
    expect(stub.urls[1]).toBe('/api/players/bedroom-speaker/queue')

    // Kitchen's response arrives AFTER the switch: it describes a player
    // no longer in focus — it must not paint the bedroom bar.
    stub.releaseOne({ status: 200, body: SNAP_A })
    await flush()
    expect(result.current.snapshot).toBeNull()

    stub.releaseOne({ status: 200, body: SNAP_B })
    await flush()
    expect(result.current.snapshot).toEqual(SNAP_B)
  })
})

describe('error semantics and retry', () => {
  it('keeps the last good snapshot while the error is active; retry fetches immediately and clears it', async () => {
    const stub = stubQueue({ status: 200, body: SNAP_A })
    const { result } = renderPoll('kitchen-speaker')
    await flush()
    expect(result.current.snapshot).toEqual(SNAP_A)

    stub.setNext({ status: 502, body: ma502 })
    await advance(POLL_INTERVAL_MS)
    expect(result.current.error).toBeInstanceOf(ApiError)
    expect((result.current.error as ApiError).type).toBe('ma_error')
    // Last-good semantics (documented in useQueuePoll.ts): the snapshot
    // was a true observation — it survives the failure, `error` marks it
    // stale; the bar renders the Alert + Retry from `error`.
    expect(result.current.snapshot).toEqual(SNAP_A)

    stub.setNext({ status: 200, body: SNAP_B })
    act(() => {
      result.current.retry()
    })
    await flush()
    expect(stub.fetchMock).toHaveBeenCalledTimes(3)
    expect(result.current.error).toBeNull()
    expect(result.current.snapshot).toEqual(SNAP_B)
  })
})
