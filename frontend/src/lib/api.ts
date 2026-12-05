// D1/D4/D7 client core (intent 4).
//
// URL derivation (D1): the API base is the document *pathname* with
// trailing slashes stripped — `/api/sonduit` under the panel, `` bare. The
// hash router keeps view routes out of the pathname, so it only ever holds
// the serving path. Every request is `apiBase + '/api' + path`.
//
// D7: the client NEVER sets identity headers. `X-Remote-User-Id`,
// `X-Remote-User-Name` and `X-Remote-User-Display-Name` are added
// server-side by the HA supervisor to every proxied request; a
// client-supplied value would be spoofable noise over the proxy's.

import type {
  MaCredential,
  MaStatus,
  PlayResponseBody,
  PlayerCommand,
  PlayerInfo,
  PlaybackSelector,
  QueueSnapshotMirror,
  StatsHistoryRow,
  StatsSummary,
  SurpriseResponse,
  Whoami,
} from './types'

const API_SEGMENT = '/api'

export function deriveApiBase(pathname: string): string {
  const stripped = pathname.replace(/\/+$/, '')
  // With hash routing a single-segment pathname is the app on the bare
  // path (an Ingress prefix is always multi-segment: /api/<slug>); a
  // multi-segment pathname is exactly the prefix to prepend.
  const segments = stripped.split('/').filter((segment) => segment.length > 0)
  return segments.length >= 2 ? stripped : ''
}

export function apiUrl(path: string, pathname: string = window.location.pathname): string {
  return deriveApiBase(pathname) + API_SEGMENT + path
}

/** Structured `{"error": {"type", "detail"}}` failure (502/503/404/400…). */
export class ApiError extends Error {
  readonly type: string
  readonly detail: string

  constructor(type: string, detail: string) {
    super(`${type}: ${detail}`)
    this.name = 'ApiError'
    this.type = type
    this.detail = detail
  }
}

/** One standard pydantic 422 entry; `input` verbatim (the D5 addressing). */
export interface ValidationEntry {
  type: string
  loc: (string | number)[]
  msg: string
  input: unknown
}

/** Standard pydantic 422 body (`{"detail": [...]}`) — the frozen D7 shape. */
export class ValidationErrors extends Error {
  readonly detail: ValidationEntry[]

  constructor(detail: ValidationEntry[]) {
    super(`validation failed (${detail.length} entries)`)
    this.name = 'ValidationErrors'
    this.detail = detail
  }
}

function parseStructuredError(body: unknown, status: number, statusText: string): ApiError {
  const error = (body as { error?: { type?: unknown; detail?: unknown } } | null)?.error
  if (error && typeof error.type === 'string') {
    return new ApiError(error.type, typeof error.detail === 'string' ? error.detail : '')
  }
  return new ApiError('http_error', `${status} ${statusText}`)
}

export async function apiFetch<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(apiUrl(path), init)
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    body = null
  }
  if (!response.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail
    if (response.status === 422 && Array.isArray(detail)) {
      throw new ValidationErrors(detail as ValidationEntry[])
    }
    throw parseStructuredError(body, response.status, response.statusText)
  }
  return body as T
}

/** GET /api/players — the fixed four-field player subset (U4/D6). */
export async function listPlayers(): Promise<PlayerInfo[]> {
  return apiFetch<PlayerInfo[]>('/players')
}

/** POST /api/playback-plan/play — exactly one selector form plus the
 * player (D2/D6); the frozen response is the plan shape + queue snapshot. */
export async function playOn(
  selector: PlaybackSelector,
  playerId: string,
): Promise<PlayResponseBody> {
  return apiFetch<PlayResponseBody>('/playback-plan/play', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ player_id: playerId, ...selector }),
  })
}

/** GET /api/players/{player_id}/queue — the frozen queue snapshot (U5).
 * The playerId is percent-encoded (player ids carry spaces and other
 * URL-unsafe characters). */
export async function getQueue(playerId: string): Promise<QueueSnapshotMirror> {
  return apiFetch<QueueSnapshotMirror>(`/players/${encodeURIComponent(playerId)}/queue`)
}

/** POST /api/players/{player_id}/cmd/{action} — one whitelisted transport
 * command, response is the same queue snapshot (U5). NO request body: the
 * U2 route takes only path parameters (`action` is a `Literal` path
 * parameter), so none is sent. */
export async function playerCmd(
  playerId: string,
  action: PlayerCommand,
): Promise<QueueSnapshotMirror> {
  return apiFetch<QueueSnapshotMirror>(`/players/${encodeURIComponent(playerId)}/cmd/${action}`, {
    method: 'POST',
  })
}

/** GET /api/stats/summary?days= — counts + the three top-lists over the
 * requesting user's play rows (intent 9 U3/D3, U5). `days` goes verbatim
 * into the query; the backend CLAMPS it into 1–365 and echoes the window it
 * actually used as `window_days` (the response, not the argument, is the
 * truth about the window). Identity stays the proxy's (invariant 25): this
 * is an `apiFetch` call like every other, so it carries no identity header. */
export async function getStatsSummary(days: number): Promise<StatsSummary> {
  return apiFetch<StatsSummary>(`/stats/summary?days=${days}`)
}

/** GET /api/stats/history?limit= — most-recent-first history rows with the
 * track projection, a BARE array (the U3 list-route convention). Same
 * invariant-25 rule as getStatsSummary. */
export async function getStatsHistory(limit: number): Promise<StatsHistoryRow[]> {
  return apiFetch<StatsHistoryRow[]>(`/stats/history?limit=${limit}`)
}

/** GET /api/whoami — the identity the proxy gave this request (intent 9 U6/D6).
 * This call is the reason invariant 25 needs an extended pin: the chip it feeds
 * DISPLAYS an identity, so a future "optimization" that passed the user id as a
 * parameter (or set the header so the server would echo it back) would turn the
 * server's read into client input. It is an `apiFetch` call like every other and
 * sends no identity header — `backend/tests/test_whoami_api.py` pins that the
 * server ignores a `?user_id=` too. */
export async function getWhoami(): Promise<Whoami> {
  return apiFetch<Whoami>('/whoami')
}

/** GET /api/library/surprise?limit=&seed= — D5's weighted draw, returned as
 * `TrackOut` rows plus the raw affinity (U4's shape, so U6's Library rendering is
 * pure reuse). `seed` is optional and only ever forwarded when the caller has
 * one: absent means the server draws from its own entropy and echoes `seed: null`.
 * Zero writes server-side (invariant 38) — "a surprise is not a play". */
export async function getSurprise(limit: number, seed?: number): Promise<SurpriseResponse> {
  const query = seed === undefined ? `limit=${limit}` : `limit=${limit}&seed=${seed}`
  return apiFetch<SurpriseResponse>(`/library/surprise?${query}`)
}

/** GET /api/ma/status — the MA connection truth (app-distribution U04): token
 * state plus the effective base/stream URLs the backend would use. Read-only and
 * MA-free by contract (the route answers when MA is down), so it is a plain
 * `apiFetch` like every other call — no identity header (invariant 25), and the
 * ingress prefix comes from `apiUrl` (invariant 14). The token VALUE is never in
 * the response, so nothing here can leak it. */
export async function getMaStatus(): Promise<MaStatus> {
  return apiFetch<MaStatus>('/ma/status')
}

/** The sign-in entry point (app-distribution U05): the login route answers 302 to
 * MA's own login page, so the caller NAVIGATES rather than fetches —
 * `window.location.href = maLoginUrl()`. Exported as a function of the pathname so
 * the ingress prefix is composed by `apiUrl` exactly like every other call
 * (invariant 14) and both shapes are pinnable here. */
export function maLoginUrl(pathname: string = window.location.pathname): string {
  return apiUrl('/ma/auth/login', pathname)
}

/** GET /api/ma/auth/credential — existence and creation stamp of the stored
 * sign-in credential (U05). The bearer VALUE is never in this body: the route is
 * the Connected state's data, and the frozen secrecy rule keeps the token out of
 * every GET. */
export async function getMaCredential(): Promise<MaCredential> {
  return apiFetch<MaCredential>('/ma/auth/credential')
}

/** POST /api/ma/auth/disconnect — delete the stored row (U05). MA-side revocation
 * is a manual Music Assistant → Settings → Profile step: no token id is persisted,
 * so there is nothing to revoke (intent Non-goals), and the route issues no MA
 * command. Answers `{"disconnected": true}` and is idempotent. */
export async function postMaDisconnect(): Promise<{ disconnected: boolean }> {
  return apiFetch<{ disconnected: boolean }>('/ma/auth/disconnect', { method: 'POST' })
}
