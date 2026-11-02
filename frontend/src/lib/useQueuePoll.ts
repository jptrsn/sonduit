// NowPlayingBar queue polling (unit 05, criterion 1).
//
// The bar polls sonduit ONLY — no MA/HA WebSocket in the browser (intent-4
// boundary) — and this module is NOT an event channel: it must never
// publish or subscribe `sonduit:*` events (invariant 28; pinned again in
// the test file header).
//
// While mounted AND `playerId` non-null AND document.visibilityState is
// "visible": one getQueue immediately (mount / playerId change /
// hidden→visible return) and then one per POLL_INTERVAL_MS. A tick landing
// mid-flight is SKIPPED (single in-flight request — no pile-up). Hidden
// stops the interval entirely (no new requests until visible again);
// unmount clears it (no timer leak).
//
// Last-good snapshot semantics, scoped to the CURRENT playerId (a
// playerId CHANGE clears snapshot+error immediately — review F2):
// `snapshot` is the last SUCCESSFUL poll and is KEPT while `error` is
// active — it was a true observation of the recent past, and the hook
// never shows an unobserved state. `error` is the staleness marker
// consumers render (inline Alert + Retry, controls disabled — the bar's
// contract, step 2). `retry` is a manual immediate fetch; a success
// clears `error`.

import { useCallback, useEffect, useRef, useState } from 'react'
import { getQueue } from './api'
import type { QueueSnapshotMirror } from './types'

export const POLL_INTERVAL_MS = 5000

export interface QueuePoll {
  snapshot: QueueSnapshotMirror | null
  error: Error | null
  retry: () => void
}

export function useQueuePoll(playerId: string | null): QueuePoll {
  const [snapshot, setSnapshot] = useState<QueueSnapshotMirror | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [visible, setVisible] = useState(() => document.visibilityState === 'visible')
  const inFlightId = useRef<string | null>(null)
  const activeId = useRef<string | null>(playerId)
  const prevPlayerId = useRef<string | null>(playerId)

  const fetchOnce = useCallback(async () => {
    const id = playerId
    // Single in-flight per player: a tick landing mid-flight skips. A
    // playerId CHANGE is not a tick — it must fetch immediately even if
    // the superseded player's request is still in flight (its response is
    // discarded by the activeId guard below).
    if (id === null || inFlightId.current === id) {
      return
    }
    inFlightId.current = id
    try {
      const next = await getQueue(id)
      if (activeId.current !== id) {
        return
      }
      setSnapshot(next)
      setError(null)
    } catch (err) {
      if (activeId.current !== id) {
        return
      }
      setError(err instanceof Error ? err : new Error(String(err)))
    } finally {
      if (inFlightId.current === id) {
        inFlightId.current = null
      }
    }
  }, [playerId])

  useEffect(() => {
    const onVisibility = () => setVisible(document.visibilityState === 'visible')
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [])

  useEffect(() => {
    activeId.current = playerId
    // A playerId CHANGE (including → null) drops the PREVIOUS player's
    // last-good snapshot and error immediately (review F2): keeping them
    // until the new player's first response would have the bar showing
    // A's item while its controls POST to B — a lie about B. Last-good
    // semantics apply only WITHIN one playerId (error = staleness
    // marker); a visibility round-trip is not a change.
    const changed = prevPlayerId.current !== playerId
    prevPlayerId.current = playerId
    if (playerId === null || changed) {
      setSnapshot(null)
      setError(null)
    }
    if (playerId === null) {
      return
    }
    if (!visible) {
      return
    }
    void fetchOnce()
    const interval = setInterval(() => {
      void fetchOnce()
    }, POLL_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [playerId, visible, fetchOnce])

  const retry = useCallback(() => {
    void fetchOnce()
  }, [fetchOnce])

  return { snapshot, error, retry }
}
