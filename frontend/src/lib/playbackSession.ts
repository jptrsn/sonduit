// The last-started player session (unit 05, criterion 2 / invariant 28).
//
// U4's PlayerPickerDialog writes the player id on a SUCCESSFUL playOn; the
// App shell subscribes and feeds it to NowPlayingBar. This module singleton
// is the ONE sanctioned coupling between the two — the unit spec names it
// explicitly as NOT a third `sonduit:*` window event (invariant 28 keeps
// cross-component refresh to the two pinned CustomEvents). Module-internal
// listener callbacks only: nothing touches window, nothing dispatches or
// adds an event listener.
//
// There is deliberately NO persistence: a page reload starts with no
// session (the bar is absent until a new launch — the honest behaviour,
// pinned in the step-3 e2e spec text).

type PlayerIdListener = (playerId: string | null) => void

let currentPlayerId: string | null = null
const listeners = new Set<PlayerIdListener>()

/** Store the id and notify every current subscriber. */
export function setPlayerId(playerId: string): void {
  currentPlayerId = playerId
  for (const listener of listeners) {
    listener(playerId)
  }
}

export function getPlayerId(): string | null {
  return currentPlayerId
}

/** Register a subscriber; the returned function removes it (idempotent). */
export function subscribePlayerId(listener: PlayerIdListener): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/**
 * Test-only: clear the stored id and every subscriber so the module
 * singleton cannot leak between tests (vitest isolates files, not cases).
 */
export function __resetForTests(): void {
  currentPlayerId = null
  listeners.clear()
}
