---
status: completed
workflow: default
depends_on: [unit-02-static-playlists]
discipline: backend
---

# Unit 03: Playlist API Surface (CRUD, items, rule evaluation, rule-fields)

The HTTP half of US-07/US-08/FR-1.4/FR-1.5: the REST surface pinned in
intent D7 — playlist CRUD, static item operations (with the (a) trigger
observable end-to-end over HTTP), computed smart membership, and
`GET /playlists/rule-fields` for the intent-4 rule editor. This unit is
what the `ingress-ui` intent consumes, so the D7 contract (routes, shapes,
error types) is normative.

## Scope

- `backend/app/api/playlists.py` — `router` + request/response models +
  `register_playlist_error_handlers(application)` (pattern of
  `app/api/providers.py`):
  - Routes per D7: `GET /playlists`, `GET /playlists/{playlist_id}`,
    `POST /playlists` (201), `PATCH /playlists/{playlist_id}`,
    `DELETE /playlists/{playlist_id}` (204), `GET
    /playlists/{playlist_id}/items`, `POST /playlists/{playlist_id}/items`
    (200, updated membership), `DELETE
    /playlists/{playlist_id}/items/{track_id}` (204), `PATCH
    /playlists/{playlist_id}/items` (200, updated membership), `GET
    /playlists/rule-fields`.
  - User resolution per request: `resolve_user_id(request.headers.get
    (REMOTE_USER_HEADER))` — the first API-level use of invariant 7.
  - Models: `PlaylistCreate {name, is_smart: bool = False, rules: dict |
    None, items: list[ItemPayload] | None}`, `PlaylistPatch {name?,
    rules?}`, `ItemsAdd {items: list[ItemPayload]}`, `ItemMove
    {track_id: int, position: int}`, `ItemPayload {provider,
    provider_item_id, title, artist?, album?, duration?, artwork_url?}`,
    `PlaylistOut {id, name, is_smart, track_count, created_at,
    updated_at}`, `PlaylistDetailOut` (+ `rules` for smart),
    `PlaylistItemOut` (the D7 item shape), `RuleFieldsOut`.
  - `rules` in the create/patch bodies is accepted as `dict` and validated
    through `validate_rules` (unit-01) — a grammar violation is a standard
    pydantic 422 (wrap the `ValidationError`'s location/message so the
    failing condition is addressable by an editor).
  - Error mapping (registered handlers): `PlaylistNotFound` → 404
    `{"error": {"type": "playlist_not_found", "detail": …}}`;
    `PlaylistItemNotFound` → 404 `playlist_item_not_found`;
    `PlaylistKindError` → 400 with the type carried by the exception
    (`smart_playlist_readonly` / `static_playlist_no_rules`); repository
    `ValueError`s (bad name, smart without rules) → 422.
  - `POST /playlists` returns 201 with `PlaylistOut`; `DELETE` 204;
    `GET /playlists/rule-fields` returns `rule_fields_catalog()`
    (unit-01) verbatim.
- `backend/app/main.py` — include the router under `/api` and call
  `register_playlist_error_handlers` (follow the existing registration
  lines; nothing else changes).
- Tests: `tests/test_playlists_api.py`, `tests/test_playlist_items_api.py`
  (the `conftest.client` fixture — temp DB, mocked MA, HA scrubbed; DB
  assertions through `client.app.state.db` where the behaviour lives below
  the HTTP surface).
- No changes to `app/db/playlists.py` or `app/playlists/rules.py` except
  where this unit's tests expose a real bug (record as a DEVIATION). No MA
  calls. No schema changes. No new dependencies.

## Build steps

(The overnight pipeline builds one step per subagent, gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Playlist CRUD endpoints**
  (`app/api/playlists.py` — list/get/create/patch/delete + models +
  registered handlers, `app/main.py`, `tests/test_playlists_api.py`):
  D7 CRUD routes, error shapes, ownership, ingress. Covers criteria 1–5,
  11 (the ingress half).
- **Step 2 — Item endpoints**
  (extend `app/api/playlists.py` — items get/post/delete/patch,
  `tests/test_playlist_items_api.py`): item routes incl. the (a) trigger
  end-to-end over HTTP and cross-kind 400s. Covers criteria 6–9, 11 (the
  ingress half).
- **Step 3 — Rule-fields + end-to-end journeys**
  (extend `app/api/playlists.py` — `GET /playlists/rule-fields`; extend
  `tests/test_playlist_items_api.py` — the journey tests): the catalog
  endpoint and the full user journeys (context-menu create, rule-editor
  create, rating-driven membership change). Covers criteria 10–12.

## Completion Criteria

- [ ] `GET /playlists`: only the current user's playlists (honours
      `X-Remote-User-Id`; a missing header resolves to the default user —
      invariant 7), both kinds, `ORDER BY name`, with correct
      `track_count` (static = membership count, smart = compiled count)
      (tests).
- [ ] `POST /playlists`: static → 201 (with and without initial `items` —
      the context-menu instant-create flow); smart → 201 with the rules
      persisted (reflected in `GET /playlists/{id}`); invalid rules → 422
      naming the failing condition; rules on a static → 400
      `static_playlist_no_rules`; items on a smart → 400
      `smart_playlist_readonly`; blank/over-long name → 422 (tests).
- [ ] `GET /playlists/{id}`: meta + `rules` (smart) + `track_count`; a
      playlist owned by another user → 404 `playlist_not_found` (no
      existence leak) (tests).
- [ ] `PATCH /playlists/{id}`: rename works for both kinds; rules update
      works for smart only (static → 400 `static_playlist_no_rules`);
      `updated_at` re-stamped, `created_at` unchanged (tests).
- [ ] `DELETE /playlists/{id}`: 204; the playlist and its memberships are
      gone while the referenced `tracks` rows survive; a second delete →
      404 (tests).
- [ ] `GET /playlists/{id}/items` (static): the stored membership in
      `position` order, full D7 item shape incl. the owner's rating (tests).
- [ ] `GET /playlists/{id}/items` (smart): the computed membership —
      fixture rules → exact set, sort order, limit applied (tests).
- [ ] `POST /playlists/{id}/items` — trigger (a) end-to-end: an unindexed
      item creates a `tracks` row (UTC `date_added`, the supplied
      metadata) and a membership row; the 200 body is the updated
      membership; re-adding the same item → 200 with unchanged membership
      and `date_added` byte-identical; on a smart playlist → 400
      `smart_playlist_readonly`; an item missing `title` → 422 with no
      DB writes (tests, asserting through `client.app.state.db`).
- [ ] `DELETE /playlists/{id}/items/{track_id}` → 204 with the survivors
      renumbered dense; `PATCH /playlists/{id}/items` (move) → 200 with
      the renumbered membership (clamp honoured); a non-member → 404
      `playlist_item_not_found` (tests).
- [ ] `GET /playlists/rule-fields`: the body is exactly
      `rule_fields_catalog()`'s content (assert equality against the
      unit-01 module constants — the intent-4 editor's contract) (test).
- [ ] Ingress: `GET /playlists` and `POST /playlists/{id}/items` answer
      identically at the bare path and under an `X-Ingress-Path` prefix
      (invariant 14) (tests).
- [ ] End-to-end journeys: (i) context-menu flow — one `POST /playlists`
      with `items` creates the playlist, the memberships, and the
      `tracks` rows in a single round trip; (ii) rule-editor flow —
      `POST /playlists` (smart) → `GET items` matches the rule → a rating
      change (applied at the repository level via `set_user_rating` on
      `client.app.state.db` — there is no ratings API in v1) changes the
      smart playlist's membership on the next read (tests).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
