// Captured verbatim from the merged backend (branch base main@6b4de2f) by
// driving the real app with FastAPI TestClient + the mocked MA — not
// hand-written. The 422/grammar shapes are frozen (intent 3 D7);
// backend/tests/test_playlists_api.py::test_create_invalid_rules_422_naming_condition
// is the backend-side pin of the same shape.

/** GET /api/playlists → `PlaylistOut[]` (one static playlist). */
export const playlistsList = [
  {
    id: 1,
    name: 'Road Trip',
    is_smart: false,
    track_count: 0,
    created_at: '2026-10-27T14:13:37.261359Z',
    updated_at: '2026-10-27T14:13:37.261359Z',
  },
]

/** GET /api/playlists/999 → 404 structured error. */
export const playlist404 = {
  error: { type: 'playlist_not_found', detail: 'playlist 999 not found' },
}

/** POST /api/playlists (rules on static) → 400 structured error. */
export const kind400 = {
  error: { type: 'static_playlist_no_rules', detail: 'static playlists carry no rules' },
}

/** GET /api/providers with MA unreachable → 503 structured error. */
export const ma503 = {
  error: { type: 'ma_unavailable', detail: 'could not reach MA: connection refused' },
}

/** GET /api/providers with MA answering 500 → 502 structured error. */
export const ma502 = {
  error: {
    type: 'ma_error',
    detail: "MA command 'providers' failed with HTTP 500: internal error",
  },
}

/** POST /api/playlists with `{"field": "title", "op": "badop", "value": "x"}` → 422. */
export const grammar422 = {
  detail: [
    {
      type: 'value_error',
      loc: [],
      msg: "Value error, operator 'badop' is not allowed for field 'title' (allowed: contains, =)",
      input: { field: 'title', op: 'badop', value: 'x' },
    },
  ],
}

/** GET /api/providers against the e2e mock MA (Tidal inactive — ma_fixtures data). */
export const providersList = [
  {
    provider_id: 'local--1',
    domain: 'filesystem',
    name: 'Local Files',
    type: 'music',
    active: true,
    in_scope: true,
  },
  {
    provider_id: 'spotify--s',
    domain: 'spotify',
    name: 'Spotify',
    type: 'music',
    active: true,
    in_scope: true,
  },
  {
    provider_id: 'tidal--t',
    domain: 'tidal',
    name: 'Tidal',
    type: 'music',
    active: false,
    in_scope: true,
  },
]
