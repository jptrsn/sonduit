---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: File Source of Truth — provider_mappings Extraction + Shared Eligibility (TDD)

Intent D5 (human fork) is normative, amended 2026-11-25 (B3 fork resolved —
option (a′), declared-root): the real `music/item_by_uri` serialization
(facts 1–2) has **no top-level `url`** and **never sets `url` on a track
mapping** — the track file identity is `provider_mappings[*].item_id` (the
provider-relative path) joined with the operator-declared scan root (fact
7); MA's file-change token is `provider_mappings[*].details` (fact 4).
U5-of-intent-6's `item.get("url")` and the fixture's top-level `url` keys
are fixture drift. This unit is **TDD**: it writes the eligibility module
every later unit of this intent imports, and it fixes `media_api` to the
real shape.

## Frozen contract

- `backend/app/sync/__init__.py` (new, empty) + `backend/app/sync/eligibility.py` (new):
  ```python
  @dataclass(frozen=True)
  class FileMapping:
      url: str           # COMPOSED: posixpath.join(scan_root, mapping.item_id)
      details: str | None  # MA's change token (fact 4: str(int(st_mtime)))
      domain: str        # provider_mappings[*].provider_domain
      instance_id: str   # provider_mappings[*].provider_instance
      available: bool    # provider_mappings[*].available (E6 gate lives in eligible)

  FILESYSTEM_LOCAL_DOMAIN = "filesystem_local"   # fact 3, verbatim

  def file_mapping(item: dict, scan_root: str = "") -> FileMapping | None:
      """The FIRST qualifying mapping (deterministic: sort by
      (instance_id, item_id, details or "") — the pair is refined to a TOTAL
      key so an exact (instance_id, item_id) tie is not settled by MA's list
      order) over provider_mappings whose domain == FILESYSTEM_LOCAL_DOMAIN,
      whose provider_instance is a str, and whose item_id is a non-empty str
      that is relative, contains no ".." segment, and composes inside
      scan_root; returns the FileMapping with url = posixpath.join(scan_root,
      item_id). None when scan_root is not a non-empty str, or
      provider_mappings is missing/not-a-list, or no mapping qualifies.
      NEVER reads mapping["url"] as a path source (fact 2) and never raises.
      'available' does NOT qualify or disqualify here: unit 03 must be able
      to distinguish 'a local file whose provider is offline' from 'not a
      local file'."""

  def is_ha_served(mapping: FileMapping) -> bool:
      """mapping.url.startswith('/media/')  (inherited intent-6 fact 11)."""

  def eligible(item: dict, scan_root: str = "") -> FileMapping | None:
      """file_mapping(item, scan_root) if it exists, mapping.available is
      True, and is_ha_served(mapping) — MA's own reader refuses an
      unavailable mapping (_track_representative_path @2.10.13:1429); this
      is the once-and-only place that gate is expressed (invariant 32)."""
  ```
- Option `SONDUIT_MA_LOCAL_PATH: ""` (str; invariant 20; conftest env-scrub
  for it — leak-class pattern). **FORCED-PLACEMENT NOTE:** the approved
  amendment proposal named `backend/app/config.py` for this option, but that
  file does not exist in this repository (verified against `backend/app/`) —
  the codebase convention is module-local env reads via pure functions over
  `environ` (`main.py::_playback_events_enabled`). The reader is therefore
  `app/sync/eligibility.py::ma_local_scan_root(environ)` (invariant 32 keeps
  the rule in one place; `media_api` passes `os.environ` per call). What was
  human-approved is the option's semantics (name, `""` default, honest-0
  when unset), not the file name. The `app/config.yaml` entry rides U6 (D-A1).
- `backend/app/subsonic/media_api.py` (extend): `_stream_or_download`'s
  branch gate becomes `mapping = eligible(item, scan_root=option)` …
  `if mapping is None: honest error 0`; `_media_content_id(mapping.url)`
  (composed path) replaces `_media_content_id(url)`. The frozen order (auth
  → parse id → row → item cache → branch) and every message/code/cache
  behavior are UNCHANGED; only the url source moves. Its docstring's
  "fact 10" citation updates to intent-8 facts 2/4/7.
- `backend/tests/ma_fixtures.py` (sanctioned shape correction, D5):
  `LOCAL_TRACK` (f-1) and `LOCAL_TRACK_OUTSIDE` (f-2) lose their top-level
  `url` keys; each gains
  `"provider_mappings": [{"item_id": <relative path whose join with the
  test's scan_root yields the old top-level url>, "provider_domain":
  "filesystem_local", "provider_instance": <its provider>, "available":
  True, "in_library": True, "is_unique": False, "url": None, "details":
  "<an int-string mtime, e.g. '1730000000'>", "audio_format": {}}]` —
  **`url: null` is the wire shape for tracks** (fact 2, live-verified);
  `SPOTIFY_TRACK` gains `"provider_mappings": []`. `PROVIDERS` fixture
  rows' local `domain` → `"filesystem_local"` (fact 3). NEW fixture
  `LOCAL_TRACK_FLAT_URL`: a `filesystem_local`-item whose dict carries ONLY
  a top-level `url` (no provider_mappings) — the drift guard.
- No route, no schema, no main.py change in this unit.

## Scope

`app/sync/__init__.py`, `app/sync/eligibility.py` (including the
`ma_local_scan_root` option reader — see the contract's FORCED-PLACEMENT
NOTE: the proposal's `app/config.py` does not exist in this repo), the
url-source lines of
`app/subsonic/media_api.py`, the fixture corrections above +
`backend/tests/test_sync_eligibility.py` (new), the existing
media-redirect test file's fixture-name references, and the conftest
env-scrub for the new option. NOT in scope: any new route, any auth,
`file_meta`, scrobbles, `app/config.yaml` (U6).

## Build steps

1. `test_sync_eligibility.py` FIRST (red): `file_mapping`/`is_ha_served`/
   `eligible` over (a) a fact-2-exact item (qualifies; mapping carries
   `url: null`, composed url verbatim), (b) multiple mappings —
   deterministic first pick asserted with the `(instance_id, item_id,
   details)` key, including an exact `(instance_id, item_id)` tie resolved
   by `details` (never by MA list order), (c) `filesystem_smb`-domain
   mapping → None (fact 3), (d) missing/empty/non-list `provider_mappings`
   → None, (e) `scan_root` `""`/non-str → None everywhere (D-A1),
   (f) composed `/share/...` (scan_root outside `/media`) → `file_mapping`
   returns it, `eligible` does not, (g) `item_id` absolute, `..`-segment,
   or escaping the root → None (D-A3), (h) `available: False` →
   `file_mapping` returns the mapping, `eligible` returns None.
2. Implement `eligibility.py`; green.
3. Correct `ma_fixtures.py` (frozen contract above; track mappings carry
   `url: null` — the wire shape); run the FULL suite — the redirect tests
   must pass against the corrected fixtures with `SONDUIT_MA_LOCAL_PATH`
   set (the two-claim rule: the same harness that now passes must fail the
   next step when reverted; record the red observation in the report).
4. `media_api.py` url-source switch to `eligible(item, scan_root=option)`
   + docstring citation (facts 2/4/7); the `LOCAL_TRACK_FLAT_URL` pin:
   stream/download on it answers the honest error 0; the option-unset pin:
   even a corrected item answers the honest error 0; a set-option corrected
   item still 302s with MockHA's signed Location byte-equal (the existing
   assertions hold).

## Completion Criteria

- `file_mapping` returns None (never raises) for: missing key, non-list,
  entries missing fields, non-str `provider_instance`, empty/absolute/
  `..`-segment/escaping `item_id`, the non-`filesystem_local` domains
  `filesystem_smb`/`filesystem_nfs`/`filesystem_google_drive`/
  `filesystem_onedrive`/`webdav` (fact 3), and `scan_root` empty/non-str.
- `file_mapping` NEVER reads a mapping `url` as a path source (pin: no
  `.get("url")`/`["url"]` read of mappings inside `eligibility.py` — AST or
  equivalent); `available` gates only `eligible()` (unit-03 reason
  attribution depends on `file_mapping` seeing unavailable mappings).
- Determinism pin: two calls on the same item → identical FileMapping, and
  the `(instance_id, item_id, details or "")` sort order is asserted with a
  two-`filesystem_local`-mapping item including an exact pair tie (D-A4).
- `media_api`: the real-shape item (corrected fixture, option set)
  redirects — one `music/item_by_uri` + one `media_source/resolve_media` on
  first call, cached on second (existing cache pins green);
  `LOCAL_TRACK_FLAT_URL` → error 0 with `_NOT_SERVED` message; option unset
  → the corrected item also answers error 0 (the off-until-configured pin,
  D-A1).
- Counter-free and invariant-2 byte-identity preserved (existing
  U5-of-intent-6 pins untouched).
- `grep -c '"url":' backend/tests/ma_fixtures.py` counts ONLY the
  provider_mappings entries + image paths (pin: no top-level item `url`
  key remains — an AST or exact-key-walk check in a test, not a grep);
  every track mapping's `url` is `None` (the wire shape, fact 2).
- Full backend suite green; ruff check + format clean.
