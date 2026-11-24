# Report — intent 8 `local-file-sync` elaboration (2026-11-24)

UNIT local-file-sync (elaboration): COMPLETE — **all four human forks
answered 2026-11-24; `intent.md` `status: approved`; issues emitted to
GitHub (`sonduit-unit`, serial `Depends on:` chains).**

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/local-file-sync/intent.md` + six unit specs
  for §6.4 (LOCKED: "Manifest carries checksum + mtime; delta sync with
  size budgets, resume, WiFi-only option. No offline download of licensed
  streams"), FR-3.1's manifest + background-reconciliation REST half, and
  US-10's sync-client contract — grounded in **primary sources** (raw
  GitHub at MA server 2.10.6 + music-assistant-models 1.1.205 + HA apps
  configuration docs), not memory or fixtures; invariants respected (2, 6,
  9, 10/14, 12, 16, 17, 18/19, 20, 23, 25, 30 — each cited at its
  decision); AGENTS.md dependency rule satisfied with **zero** new
  dependencies; quality_gates = the seven (backend-only units — the four
  frontend gates run as untouched-code regressions at intent close);
  Completion Criteria phrased as OBSERVED behaviour (command logs,
  byte-identity dumps, hashlib monkeypatch counters); strict-serial unit
  split with frozen contracts; gitflow noted (factory branches off
  `develop`).
  Did you run it:        YES
  What you observed:
  - **THE FINDING (strongest evidence of the session): intent 6 fact 10 is
    wrong as implemented.** The real `music/item_by_uri` serialization has
    **no top-level `url`** — the file path is `provider_mappings[*].url`,
    the change token `provider_mappings[*].details`. `media_api.py`'s
    `item.get("url")`, the `ma_fixtures.py` `url` keys, and the merged U5
    tests are mutually consistent and none matches MA (§6.7's
    offline-download half can only ever have answered honest error 0 on
    real MA). Recorded as **blocker B3**; the fix is this intent's U1
    (fork D5, approved) with real-serialization pins and the
    legacy-flat-url fixture as the negative drift guard.
  - Fact set (intent.md facts 1–6): command serialization path
    (`controller.py:1137` + `_localized_json_response`); the full
    field tables of `_MediaItemBase`/`MediaItem`/`Track`/`ProviderMapping`
    (no url; `details` carries MA's `checksum=str(int(st_mtime))` —
    `filesystem_local/helpers.py:151–175`, `__init__.py:843/1187`);
    provider domains (`filesystem_local` is the local-disk provider —
    fixtures' `"filesystem"` is drift; `filesystem_smb`/`_nfs`/
    `filesystem_google_drive`/`filesystem_onedrive`/`webdav` are distinct
    domains, which doubles as the invariant-12 scope guard); HA apps
    `map: media` read-only bind-mount semantics; inherited intent-6
    fact 11 (signed URLs, Range-capable `FileResponse` — resume is HA's).
  - Four design forks put to the human — **all answered 2026-11-24 "as
    specced (Recommended)"**: **D1** sync identity = the credential over
    `subsonic_credentials` (Bearer apiKey / Basic user+password; header
    identity rejected — direct clients are outside the proxy trust domain,
    invariant 25 generalized; new-store and HA-token alternatives rejected
    with reasoning); **D4** checksum/size = read-only `map: media` +
    lazy sha256 + stat (rejected: MA-details-only — drops half of §6.4;
    hashing-through-MA — impossible; eager hashing — write amplification;
    the invariant-9 tension resolved in the D4 WHY: a server-side hash
    read is not re-streaming — the only bytes-to-client path stays HA's
    FileResponse); **D5** the fact-10 fix rides as U1 (rejected: separate
    hotfix branch — the eligibility rule must be expressed ONCE); **D6**
    the offline telemetry batch is in this intent (idempotent per
    client-generated `event_id`, schema v7 `sync_scrobble_events`,
    (c)-trigger insert REJECTED — sync rows are (a)-triggered by
    construction).
  - Contract is complete: eligibility module + U1 fix (TDD), credential
    gate + router (U2), stateless versioned manifest with reasons + delta
    + budget (U3, the invariant-30 statelessness lesson applied to sync —
    server-side cursors rejected), file-meta stat/hash + budget (U4),
    signed-URL redirect with membership scoping + extraction of
    `signed_media_url` behind frozen pins (U5), batch + `map: media` +
    B1-allowlist widening + docs + journey (U6).
  - Emission validated: `emit_unit_issues.py --dry-run` renders 6 bodies
    with clean `Depends on:` lines (fixed from bracket-quoted form to the
    parser-matching style) and the `sonduit-unit`/never-`ready-for-dev`
    discipline; real emission assigned issue numbers and wrote
    `.issue-map.json`.
  NOT VERIFIED (honest list — human/container work per the tests-only
  device policy): real HA signed-URL issuance + Range resume over
  `LocalMediaView`; `map: media` mount under the Supervisor (the first
  container check since intent 1 — checklist in U6's docs); LAN
  reachability of the signed-URL host (`get_url(hass)` — intent 6's
  inherited caveat); real sync-client conformance.
  Deviations: none beyond the recorded ones (B3 surfaced rather than
  silently fixed; B1's resolution surface touched only by the documented
  comma-widening, default unchanged; the fixture-shape change is the
  sanctioned, fact-cited exception to "existing fixtures frozen").
GATES
  n/a for elaboration (no code change); every unit spec carries its
  OBSERVED criteria and the per-unit backend-trio gate.
