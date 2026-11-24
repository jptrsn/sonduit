---
status: pending
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: File Source of Truth — provider_mappings Extraction + Shared Eligibility (TDD)

Intent D5 (human fork) is normative: the real `music/item_by_uri`
serialization (facts 1–2) has **no top-level `url`** — the local file path is
`provider_mappings[*].url` and MA's change token is
`provider_mappings[*].details` (fact 4). U5-of-intent-6's
`item.get("url")` and the fixture's top-level `url` keys are fixture drift.
This unit is **TDD**: it writes the eligibility module every later unit of
this intent imports, and it fixes `media_api` to the real shape.

## Frozen contract

- `backend/app/sync/__init__.py` (new, empty) + `backend/app/sync/eligibility.py` (new):
  ```python
  @dataclass(frozen=True)
  class FileMapping:
      url: str          # provider_mappings[*].url — the MA-reported path
      details: str | None   # MA's change token (fact 4: str(int(st_mtime)))
      domain: str       # provider_mappings[*].provider_domain
      instance_id: str  # provider_mappings[*].provider_instance

  FILESYSTEM_LOCAL_DOMAIN = "filesystem_local"   # fact 3, verbatim

  def file_mapping(item: dict) -> FileMapping | None:
      """The FIRST mapping (deterministic: sort by (instance_id, item_id)
      over provider_mappings) whose domain == FILESYSTEM_LOCAL_DOMAIN and
      whose url is a non-empty str; None when provider_mappings is
      missing/not-a-list or no mapping qualifies."""

  def is_ha_served(mapping: FileMapping) -> bool:
      """mapping.url.startswith('/media/')  (inherited intent-6 fact 11)."""

  def eligible(item: dict) -> FileMapping | None:
      """file_mapping(item) if mapping and is_ha_served(mapping) else None."""
  ```
- `backend/app/subsonic/media_api.py` (extend): `_stream_or_download`'s
  branch gate becomes
  `mapping = file_mapping(item)` … `if mapping is None or not is_ha_served(mapping): honest error 0`;
  `_media_content_id(mapping.url)` replaces `_media_content_id(url)`. The
  frozen order (auth → parse id → row → item cache → branch) and every
  message/code/cache behavior are UNCHANGED; only the url source moves.
  Its docstring's "fact 10" citation updates to intent-8 facts 2/4.
- `backend/tests/ma_fixtures.py` (sanctioned shape correction, D5):
  `LOCAL_TRACK` (f-1) and `LOCAL_TRACK_OUTSIDE` (f-2) lose their top-level
  `url` keys; each gains
  `"provider_mappings": [{"item_id": <same as item's>, "provider_domain":
  "filesystem_local", "provider_instance": <its provider>, "available":
  True, "in_library": True, "is_unique": False, "url": <the old top-level
  value>, "details": "<an int-string mtime, e.g. '1730000000'>",
  "audio_format": {}}]`. `SPOTIFY_TRACK` gains `"provider_mappings": []`.
  `PROVIDERS` fixture rows' local `domain` → `"filesystem_local"` (fact 3).
  NEW fixture `LOCAL_TRACK_FLAT_URL`: a `filesystem_local`-item whose dict
  carries ONLY a top-level `url` (no provider_mappings) — the drift guard.
- No route, no schema, no main.py change in this unit.

## Scope

`app/sync/__init__.py`, `app/sync/eligibility.py`, the url-source lines of
`app/subsonic/media_api.py`, the fixture corrections above +
`backend/tests/test_sync_eligibility.py` (new) and the existing
media-redirect test file's fixture-name references. NOT in scope: any new
route, any auth, `file_meta`, scrobbles, config.yaml.

## Build steps

1. `test_sync_eligibility.py` FIRST (red): `file_mapping`/`is_ha_served`/
   `eligible` over (a) a fact-2-exact item (qualifies; fields verbatim),
   (b) multiple mappings — deterministic first pick with a `filesystem_local`
   mapping outvoted by ordering rule, (c) `filesystem_smb`-domain mapping →
   None (fact 3), (d) missing/empty/non-list `provider_mappings` → None,
   (e) `/share/...` url → `file_mapping` returns it, `eligible` does not.
2. Implement `eligibility.py`; green.
3. Correct `ma_fixtures.py` (frozen contract above); run the FULL suite —
   the redirect tests must pass against the corrected fixtures (the
   two-claim rule: the same harness that now passes must fail the next step
   when reverted; record the red observation in the report).
4. `media_api.py` url-source switch + docstring citation; the
   `LOCAL_TRACK_FLAT_URL` pin: stream/download on it answers the honest
   error 0 (and a corrected item still 302s with MockHA's signed Location
   byte-equal — the existing assertions hold).

## Completion Criteria

- `file_mapping` returns None (never raises) for: missing key, non-list,
  entries missing fields, empty url, non-str url, and the
  non-`filesystem_local` domains `filesystem_smb`/`filesystem_nfs`/
  `filesystem_google_drive`/`filesystem_onedrive`/`webdav` (fact 3).
- Determinism pin: two calls on the same item → identical FileMapping,
  and the (instance_id, item_id)-sort order is asserted with a two-
  `filesystem_local`-mapping item.
- `media_api`: the real-shape item (corrected fixture) redirects — one
  `music/item_by_uri` + one `media_source/resolve_media` on first call,
  cached on second (existing cache pins green); `LOCAL_TRACK_FLAT_URL` →
  error 0 with `_NOT_SERVED` message.
- Counter-free and invariant-2 byte-identity preserved (existing U5-of-
  intent-6 pins untouched).
- `grep -c '"url":' backend/tests/ma_fixtures.py` counts ONLY the
  provider_mappings entries + image paths (pin: no top-level item `url`
  key remains — an AST or exact-key-walk check in a test, not a grep).
- Full backend suite green; ruff check + format clean.
