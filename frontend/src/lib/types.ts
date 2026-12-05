// The frozen backend shapes as TS types (D4 = D7 item shape minus
// `position`; browse/search/provider/catalog shapes mirror
// backend/app/ma/models.py, app/api/ma.py, app/api/providers.py,
// app/api/playlists.py and app/playlists/rules.py; playback shapes mirror
// app/api/playback.py — do not drift).

export interface PlaylistOut {
  id: number
  name: string
  is_smart: boolean
  track_count: number
  created_at: string
  updated_at: string
}

export type RuleLogic = 'ALL' | 'ANY'

export interface RuleLeaf {
  field: string
  op: string
  value: string | number
}

export interface RuleGroup {
  logic: RuleLogic
  conditions: (RuleLeaf | RuleGroup)[]
}

export interface RuleSort {
  field: string
  direction: 'asc' | 'desc'
}

/** The frozen D1 grammar: root group with root-only limit/sort. */
export interface SmartRules extends RuleGroup {
  limit?: number
  sort?: RuleSort
}

export interface PlaylistDetailOut extends PlaylistOut {
  rules?: SmartRules | null
}

/** D4/D7 item shape minus `position` (identical to GET /api/tracks items). */
export interface TrackRow {
  id: number
  provider: string
  provider_item_id: string
  title: string
  artist: string | null
  album: string | null
  duration: number | null
  artwork_url: string | null
  play_count: number
  skip_count: number
  rating: number
  date_added: string
  last_played: string | null
  last_skipped: string | null
}

/** Mirror of app/api/playlists.py PlaylistItemOut (GET/POST/PATCH items). */
export interface PlaylistItemRow extends TrackRow {
  position: number
}

/** Mirror of app/api/playlists.py ItemPayload (POST playlist / add-items).
 * `track_id` is U4-only: the track-row payload adapters carry it so the
 * context menu can build a {track_id} playback selector; the two frozen D6
 * POST bodies STRIP it (the wire shape stays the seven fields verbatim). */
export interface ItemPayload {
  provider: string
  provider_item_id: string
  title: string
  artist?: string | null
  album?: string | null
  duration?: number | null
  artwork_url?: string | null
  track_id?: number
}

/** Mirror of app/ma/models.py TrackCandidate. */
export interface TrackCandidate {
  provider: string
  provider_item_id: string
  title: string
  artist: string | null
  album: string | null
  duration: number | null
  artwork_url: string | null
  mb_track_id: string | null
  mb_album_id: string | null
  mb_artist_id: string | null
  uri: string | null
}

/** GET /api/providers/{id}/browse item (BrowseItem). */
export interface BrowseRow {
  item_id: string
  provider: string
  name: string
  media_type: string | null
  is_folder: boolean
  path: string | null
  uri: string | null
  artwork_url: string | null
  title: string | null
  artist: string | null
  album: string | null
  duration: number | null
  track: TrackCandidate | null
}

/** GET /api/search item (SearchResult). */
export interface SearchRow {
  media_type: string
  provider: string
  item_id: string
  name: string
  uri: string | null
  artwork_url: string | null
  artist: string | null
  album: string | null
  duration: number | null
  mb_track_id: string | null
  mb_album_id: string | null
  mb_artist_id: string | null
}

export interface RuleFieldEntry {
  field: string
  value_kind: string
  operators: string[]
  sort: boolean
}

/** GET /api/playlists/rule-fields payload (single source of truth, D5). */
export interface RuleFieldsCatalog {
  fields: RuleFieldEntry[]
  sort_fields: string[]
  logics: string[]
  bounds: {
    max_depth: number
    max_group_children: number
    max_leaves: number
    min_limit: number
    max_limit: number
    rating_min: number
    rating_max: number
  }
}

/** GET /api/providers entry (ProviderScopeInfo: ProviderInfo + in_scope). */
export interface ProviderInfo {
  provider_id: string
  domain: string
  name: string
  type: string
  active: boolean
  in_scope: boolean
}

/** PUT /api/providers/{id}/config and POST /api/providers/refresh rows. */
export interface ProviderConfigStatus {
  provider_id: string
  enabled: boolean
  updated_at: string
}

/** GET /api/players entry (mirror of app/api/playback.py PlayerOut, the
 * fixed four-field subset of app/ma/models.py PlayerInfo — `powered` is
 * nullable in both). */
export interface PlayerInfo {
  player_id: string
  name: string
  available: boolean
  powered: boolean | null
}

/** `queue` of the POST /playback-plan/play response (QueueStateOut). */
export interface PlaybackQueueSnapshot {
  queue_id: string
  state: string
  current_index: number | null
}

/** GET /players/{player_id}/queue `current_item` (mirror of
 * app/api/playback.py QueueCurrentItem — the D6 5-field subset of
 * app/ma/models.py QueueItemInfo; `duration` is NOT on the wire). */
export interface QueueCurrentItem {
  queue_item_id: string
  uri: string
  title: string | null
  artist: string | null
  artwork_url: string | null
}

/** GET /players/{player_id}/queue `next_item` (mirror of
 * app/api/playback.py QueueNextItem — the D6 3-field subset: `artist` and
 * `artwork_url` are NOT on the wire for next_item;
 * backend/tests/test_playback_api.py pins the exact key set). */
export interface QueueNextItem {
  queue_item_id: string
  uri: string
  title: string | null
}

/** GET /players/{player_id}/queue response and POST
 * /players/{player_id}/cmd/{action} response (mirror of
 * app/api/playback.py QueueOut, the frozen U2 6-key snapshot; `state` is
 * MA's raw PlaybackState string — no enum mapping). */
export interface QueueSnapshotMirror {
  queue_id: string
  state: string
  current_index: number | null
  current_item: QueueCurrentItem | null
  next_item: QueueNextItem | null
  elapsed_time: number | null
}

/** The whitelisted command path segment of POST /players/{player_id}/cmd/
 * {action} (mirror of app/api/playback.py PlayerCmd — a `Literal` path
 * parameter; seek/volume/anything else never reaches the route). */
export type PlayerCommand = 'play_pause' | 'next' | 'previous'

/** POST /playback-plan/play `playlist` field (PlaylistMetaOut). */
export interface PlaylistMetaOut {
  id: number
  name: string
  is_smart: boolean
}

/** Play-plan item `next_hint` (queue-bound PlayNextHint: the D3 trio plus
 * `queue_item_id` from the readback). */
export interface PlayNextHint {
  provider: string
  provider_item_id: string
  uri: string
  queue_item_id: string | null
}

/** POST /playback-plan/play item (mirror of app/api/playback.py
 * PlayPlanItem — the frozen U2 field set; `stream_url` is always null
 * (D1/D3), `track` is the row object or null (un-indexed). */
export interface PlayPlanItem {
  track: Record<string, unknown> | null
  provider: string
  provider_item_id: string
  stream_url: string | null
  duration: number | null
  artwork_url: string | null
  next_hint: PlayNextHint | null
  title: string | null
  artist: string | null
  album: string | null
  uri: string
  queue_item_id: string | null
}

/** POST /api/playback-plan/play response (PlayPlanOut): the plan shape +
 * the queue snapshot (D6). */
export interface PlayResponseBody {
  selector: string
  playlist: PlaylistMetaOut | null
  generated_at: string
  items: PlayPlanItem[]
  queue: PlaybackQueueSnapshot
}

/** The D2 selector XOR forms for POST /playback-plan/play (exactly one). */
export type PlaybackSelector =
  | { playlist_id: number }
  | { track_id: number }
  | { provider: string; item_id: string }

// ---------------------------------------------------------------- stats (U3)
// Mirrors of app/api/stats.py response models (intent 9 D3) — do not drift;
// backend/tests/test_stats_api.py pins the exact key sets server-side.

/** TopArtistOut — one row of summary `top_artists`. */
export interface StatsTopArtist {
  name: string
  plays: number
}

/** TopAlbumOut — one row of summary `top_albums`. */
export interface StatsTopAlbum {
  album: string
  artist: string | null
  plays: number
}

/** TopTrackOut — one row of summary `top_tracks`. */
export interface StatsTopTrack {
  track_id: number
  title: string
  artist: string | null
  album: string | null
  plays: number
}

/** StatsSummaryOut — GET /api/stats/summary. `window_days` is the CLAMPED
 * window the counts actually used (the backend clamps `days` into 1–365). */
export interface StatsSummary {
  window_days: number
  plays: number
  skips: number
  top_artists: StatsTopArtist[]
  top_albums: StatsTopAlbum[]
  top_tracks: StatsTopTrack[]
}

/** HistoryItemOut — one row of the bare GET /api/stats/history array. No
 * `artwork_url` (human decision 2026-12-02 on #49: the D3 projection ships
 * none and the StatsView history cell was dropped rather than amended in). */
export interface StatsHistoryRow {
  track_id: number
  title: string
  artist: string | null
  album: string | null
  kind: string
  source: string
  occurred_at: string
}

/** WhoamiOut — GET /api/whoami (intent 9 U6/D6). Server-side reads of
 * D7's proxy headers: `display_name` is `null` when the proxy sent none
 * (sonduit has no user directory and never invents one), and `is_default`
 * is the equality `user_id == DEFAULT_USER_ID` — the arm the header chip
 * renders as "Sonduit". */
export interface Whoami {
  user_id: string
  display_name: string | null
  is_default: boolean
}

/** SurpriseItemOut — a `TrackRow` plus the RAW affinity it was drawn with
 * (app/api/surprise.py subclasses TrackOut, so the row fields are byte-identical
 * to the Library's and TrackContextMenu can render them unchanged). The score is
 * the raw affinity, never the floored sampling weight. */
export interface SurpriseRow extends TrackRow {
  score: number
}

/** SurpriseOut — GET /api/library/surprise. `seed` echoes the caller's seed and
 * is `null` in the unseeded arm (the server's own entropy cannot be replayed). */
export interface SurpriseResponse {
  items: SurpriseRow[]
  seed: number | null
}

/** MaStatusOut — GET /api/ma/status (app-distribution U04, extended by U05). The
 * connection truth this process would use: never a token value, and
 * `stream_base_url` is `null` when it cannot be derived (invariant 18).
 * `token_source`'s `'signin'` member is the credential the sign-in flow stored in
 * the app DB (U05); `needs_reauth` is true only when MA refused THAT credential —
 * the one state the Connect button can fix. */
export interface MaStatus {
  token_present: boolean
  token_source: 'option' | 'signin' | 'none'
  base_url: string
  stream_base_url: string | null
  needs_reauth: boolean
}

/** MaCredentialOut — GET /api/ma/auth/credential (app-distribution U05). Existence
 * and creation stamp of the stored sign-in credential; the bearer VALUE is never
 * returned by any GET (the frozen secrecy rule), so there is nothing to leak here. */
export interface MaCredential {
  connected: boolean
  created_at: string | null
}
