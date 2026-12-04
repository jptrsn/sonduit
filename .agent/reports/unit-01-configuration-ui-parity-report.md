# Phase report — unit-01 `configuration-ui-parity` (app-distribution, 2026-12-04)

UNIT 01 (app-distribution: Configuration UI Parity — MA_STREAM_BASE_URL Option +
Env-Read Pin): COMPLETE

Issue #73. Spec: `.ai-dlc/app-distribution/unit-01-configuration-ui-parity.md`
(intent `.ai-dlc/app-distribution/intent.md`, D6). Discipline: backend. Base
`develop` @ `7d93c7f`.

GO/NO-GO CHECK
  What it was: the unit's frozen contract — (a) `app/config.yaml` carries
  `MA_STREAM_BASE_URL` in `options:` (quoted `""`, `MA_ACCESS_TOKEN` style) and
  `schema:` (`str`) with a WHY comment above the option key; (b) a new pinning
  test `test_every_env_var_the_backend_reads_is_a_ui_option_or_dev_only` in
  `backend/tests/test_app_packaging.py` that scans `backend/app/**/*.py` for
  environment reads and fails on any name outside the `options:` block ∪ the
  five-variable D6 dev-only allowlist (`HA_WS_URL`, `HA_BASE_URL`,
  `HA_ACCESS_TOKEN`, `SUPERVISOR_TOKEN`, `SONDUIT_STATIC_DIR`); (c) the docs
  rows in `app/long_description.md` + README; (d) the four pre-existing
  option/schema pins and the unit-05 invariant-20 block stay byte-identical.
  Did you run it:        YES
  What you observed: the red-before-option run failed with exactly
  `env reads are neither app options nor dev-only: MA_STREAM_BASE_URL
  (backend/app/ma/config.py:36)` while the other 11 packaging tests passed; after
  the option landed, 13/13 packaging tests pass and the negative harness (a
  deliberately added unlisted read) fails naming both fake names; `git diff`
  shows 0 deleted lines in `backend/tests/test_app_packaging.py` and
  `app/config.yaml`, so the frozen pins were not rewritten. Full backend trio:
  pytest 1760 passed, ruff check clean, ruff format --check clean (tails below).

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Wrote the pin test FIRST, with `MA_STREAM_BASE_URL` still absent from
    `app/config.yaml`, and ran `uv run pytest -q tests/test_app_packaging.py` →
    `1 failed, 11 passed` with
    `AssertionError: env reads are neither app options nor dev-only:
    MA_STREAM_BASE_URL (backend/app/ma/config.py:36) — add it to
    app/config.yaml options+schema or the D6 dev-only allowlist`. That is the
    build-step-1 red-before-option run: the scanner sees the read through the
    module constant `STREAM_BASE_URL_ENV` and the option-block diff is the only
    thing that changes between red and green.
  - Added `MA_STREAM_BASE_URL: ""` (with its WHY comment) to `options:` and
    `MA_STREAM_BASE_URL: str` to `schema:`, re-ran the same command → `13
    passed` (12 at that moment; the option pin came after).
  - Negative harness (the acceptance criterion's "red-on-addition"): created
    `backend/app/_scratch_negative_demo.py` reading `os.environ.get(
    FAKE_OPTION_ENV)` via a module constant **and** `os.environ.get(
    "ANOTHER_UNLISTED")` via a literal → the pin failed naming both
    (`ANOTHER_UNLISTED (…:7)` and `SONDUIT_DEMO_UNLISTED (…:7)`) with the file
    and line for each; deleted the scratch file and confirmed it gone. The
    scanner therefore catches a name whether it is passed as a literal or as a
    same-module constant.
  - Harness self-check (AGENTS.md negative-result rule) inside the test itself:
    before asserting absence it asserts the scanner saw
    `{"SONDUIT_STATIC_DIR", "MA_BASE_URL", "MA_STREAM_BASE_URL"}` — one literal
    read and two constant reads — and separately asserts no env-read call was
    left unresolved (`unresolved == []`), so the green result cannot come from
    the scanner seeing nothing. Confirmed live: the name list it printed during
    the red run carried `MA_STREAM_BASE_URL` at
    `backend/app/ma/config.py:36`.
  - Mutation-checked the new option pin: flipped the default to
    `MA_STREAM_BASE_URL: null` → `1 failed … default must be the quoted empty
    string`; flipped the schema to `password` → `1 failed … schema must be str`;
    restored the file and confirmed 1 passed + `git diff` back to the intended
    9 added lines. A wrong default/schema cannot pass quietly.
  - Read the real reads the pin covers (`_env_read_names` output):
    `SONDUIT_DATA_DIR` (db/database.py:50), `MA_BASE_URL`/`MA_ACCESS_TOKEN`/
    `MA_STREAM_BASE_URL` (ma/config.py:32,35,36), `HA_WS_URL`/
    `SUPERVISOR_TOKEN`/`HA_ACCESS_TOKEN`/`HA_BASE_URL` (ha/config.py:52-60),
    `SONDUIT_INGRESS_ALLOWLIST` (ingress_guard.py:69), `SONDUIT_STATIC_DIR`,
    `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD`/`SUBSONIC_API_KEYS`
    (main.py:73,97,98,107), `SONDUIT_HA_PLAYBACK_EVENTS`/
    `SONDUIT_MA_PLAYLIST_MIRROR` (main.py:138,162 — the `environ`-argument
    helpers, pinned because the app factory passes `os.environ`),
    `SONDUIT_MA_LOCAL_PATH` (sync/eligibility.py:93), `SONDUIT_SYNC_MEDIA_PATH`
    (sync/file_meta.py:86). Every one of the 17 names lands in `options:` ∪ the
    D6 five — which is what makes the pin green without an allowlist widening.
  - Read `app/ha_options.apply_options_file` and confirmed the bridge needs no
    change: it exports every non-blank string option under its own name
    (invariant 20), so `MA_STREAM_BASE_URL` flows `/data/options.json` →
    environment → `MAConfig.from_env()` with no new code. Verified the *reader*
    semantics: `MAConfig.from_env()` keeps `stream_base_url = None` for an
    empty value and derives `port + 2` from `MA_BASE_URL` (ma/config.py:36-40),
    which is why the option default is `""`. I did NOT verify a downstream
    consumer at this point — round-1 review F1 caught that I had documented one
    that does not exist; see REVIEW RESPONSE below.
  - Confirmed the frozen pins were not touched: `git diff -U0` reports **0
    deleted lines** in `backend/tests/test_app_packaging.py` (additions only —
    `import ast`, `BACKEND_APP`, the U1 section) and **0** in `app/config.yaml`.
    `test_every_option_has_a_schema_entry`,
    `test_ha_bridge_options_have_exact_defaults`,
    `test_ha_bridge_options_have_str_schema`,
    `test_ha_bridge_options_carry_why_comments` and
    `test_sync_options_have_exact_defaults_and_str_schema` pass unmodified.
  - Read the docs through the reader's eye: the `app/long_description.md` table
    row stated the empty-means-port+2 default and a LAN-reachability use
    borrowed from the spec's Subsonic wording — which round-1 review F1 showed
    to be a claim about a URL path that does not read this value. Corrected in
    round 2 (see REVIEW RESPONSE); the row now says what the value is and names
    the real first reader.

NOT VERIFIED — implemented but not exercised, and why
  - **The Supervisor UI renders the new option** (spec's own NOT VERIFIED
    line): needs an installed app — U02 (repository/store layout) and U03
    (GHCR image pipeline) have not landed, so there is no installable artifact
    to open Settings → Apps → Sonduit against. Human smoke duty.
  - `docker build` / `docker compose up` and the live HA/MA smoke
    (`docs/ha-bridge.md`): manual (human) work under the tests-only device
    policy (2026-10-12); never exercised in this run.
  - The end-to-end flow "operator types a LAN stream URL in the UI →
    `/data/options.json` → bridge exports it → Subsonic redirect uses it" was
    not exercised as one chain: only its two ends are observable in tests (the
    bridge's export behaviour in `tests/test_ha_options.py`, the reader's
    empty-vs-set behaviour in the MA config tests). The middle is invariant 20,
    which this unit deliberately did not touch.
  - That `MA_STREAM_BASE_URL`'s schema type `str` (rather than `password`) is
    the right Supervisor widget: `str` is what the frozen contract says and
    what every non-secret option in the file uses; the rendered widget itself is
    only visible in an install (see the first NOT VERIFIED entry).

DEVIATIONS — anything not done as the unit specified
  - **The frozen contract's option name is stale; the real key was pinned
    instead of the spec's.** The contract (and the issue body) names the two
    pre-existing pins as `SONDUIT_HA_PLAYLIST_MIRROR`/
    `SONDUIT_HA_PLAYBACK_EVENTS`. `SONDUIT_HA_PLAYLIST_MIRROR` exists nowhere in
    the repo except that spec sentence (`grep -rn` → 1 hit, in
    `.ai-dlc/app-distribution/unit-01-configuration-ui-parity.md:34`); the real
    key is `SONDUIT_MA_PLAYLIST_MIRROR` (`app/config.yaml:80,109`, read by
    `_playlist_mirror_enabled` at `backend/app/main.py:151,162`), which is what
    `test_ha_bridge_options_have_exact_defaults` actually pins. I pinned the
    real key, changed no pin, and left the spec text alone (spec edits are the
    maintainer's duty per `AGENTS.md`). The intent's own D6 allowlist already
    names it correctly, so this is a typo in one sentence, not a contract fork —
    hence not `needs-human`.
  - **The env-read scanner resolves same-module constants; the contract's
    literal-only form could not satisfy the build steps.** The contract says the
    reads are `os.environ.get(<NAME>`/`environ.get(<NAME>` *string literals*,
    "established by grep at elaboration". That is not true of this codebase:
    most reads pass a module constant — `DATA_DIR_ENV`
    (`backend/app/db/database.py:23,50`), `BASE_URL_ENV`/`TOKEN_ENV`/
    `STREAM_BASE_URL_ENV` (`backend/app/ma/config.py:12-14,32-36`),
    `WS_URL_ENV`/`BASE_URL_ENV`/`SUPERVISOR_TOKEN_ENV`/`ACCESS_TOKEN_ENV`
    (`backend/app/ha/config.py:20-23,52-60`), `ALLOWLIST_ENV`
    (`backend/app/ingress_guard.py:36,69`), `_SCAN_ROOT_OPTION`
    (`backend/app/sync/eligibility.py:66,93`), `_MEDIA_PATH_OPTION`
    (`backend/app/sync/file_meta.py:57,86`). A literal-only scanner sees
    `MA_STREAM_BASE_URL` not at all, so build step 1 ("red before the option
    exists") would be unreachable: a literal-only scan sees 6 of the 17 read names, leaving 11 invisible
    — a pin that passes by not looking. I implemented the scanner with `ast`
    (not regex) so it walks `os.environ.get`/`environ.get` calls and resolves a
    name from either a literal or a same-module top-level `NAME = "…"`
    assignment, and made an unresolvable name a **failure** rather than a skip
    (so a future `environ.get(prefix + suffix)` cannot quietly widen the hole).
    Both readings are named here; the constant-resolving one was chosen because
    it is the only one that can go red before the option exists, which the same
    frozen contract requires.
  - **Reads through an `environ` *parameter* are pinned too.** The contract
    excludes "`environ`-passing helpers … are not env reads", and that is right
    for `app/ha_options.apply_options_file` (it writes, and takes a dict). But
    `app/main._playback_events_enabled`/`_playlist_mirror_enabled`
    (`main.py:138,162`) and `app/sync/eligibility.eligible`/
    `file_meta.sync_media_path` (`eligibility.py:93`, `file_meta.py:86`) read a
    name through such a parameter while the app factory calls them with
    `os.environ` (`main.py:337`, `sync/api.py:332`, `subsonic/media_api.py:247`,
    `ha/media_signing.py:139`). Excluding them would leave four option names —
    the two HA-bridge gates and the two sync paths — un-pinned, i.e. the exact
    drift class D6 exists to catch. So the scanner matches `environ.get(...)`
    wherever `environ` is the local name, and the harness guard asserts it found
    them. The docstring in the test records this reading.
  - **One extra test beyond the frozen contract's list**:
    `test_ma_stream_option_has_exact_default_str_schema_and_why_comment`. The
    contract names four pins that must stay green untouched and one new test;
    completion criterion 1 (the option's exact `""` default, `str` schema and
    WHY comment) had no pin of its own once the option existed. This follows the
    file's own established convention for a unit's own options
    (`test_sync_options_have_exact_defaults_and_str_schema`, local-file-sync
    U6) and is additive: no existing test was edited.
  - `app/long_description.md` already documented `MA_STREAM_BASE_URL` as an env
    var before this unit. Rather than add a duplicate row, I refined the
    existing one to option semantics (empty = the `MA_BASE_URL` port+2
    derivation; when to set it), which is what the contract asks the row to
    say. Still one row for the name.
  - **Round 2 (review F1): the frozen spec's own doc wording is a third stale
    citation, and shipping it verbatim would have been the bigger error.** The
    contract requires the `app/long_description.md` row to say the value
    "overrides the derived MA stream-server base used for **Subsonic
    stream/redirect URLs**" (`unit-01-configuration-ui-parity.md:51-53`). That
    is not true of the shipped code: `grep -rn stream_base_url backend/app/`
    matches only `app/ma/config.py` (the field's own definition and
    `from_env()`), so nothing composes a URL from it; both Subsonic
    `stream`/`download` handlers 302 to HA's signed `/media` URL
    (`app/subsonic/media_api.py:251` via `app/ha/media_signing.py`), the one
    URL the MA client builds uses `base_url` (`app/ma/client.py:155-156`), and
    `app/playback/plan.py` always sets `stream_url: None` (D1/D3 — that is
    blocker B2, not this option). So I took the reviewer's first option (scope
    the claim to what the value is today) *and* record the mismatch here, which
    covers the reviewer's alternative as well: the row, the README row and the
    `app/config.yaml` WHY comment now say "the base MA serves its queue-session
    audio URLs from", name the actual first reader (U04's frozen
    `stream_base_url` field on `GET /api/ma/status`), point the queue-session
    URL form at B2/invariant 18, and state plainly that setting it today
    changes what the app reports rather than what a client fetches. The spec
    text is left for the maintainer, per `AGENTS.md`. This is why the option
    still earns its place: U06's runbook (`unit-06-first-install-runbook.md:40`,
    "`MA_STREAM_BASE_URL` only if LAN players must reach the stream server
    directly") needs the field to exist when U04/U05/B2 land; D6 is about
    UI-parity for env config, which this closes regardless of which URL
    eventually consumes it.

REVIEW RESPONSE — round 1 (independent review on head `59d0355c`, verdict
CHANGES REQUESTED; all five findings reproduced before acting)
  - **F1 (major, fact) — accepted and fixed.** I reproduced the reviewer's
    grep myself (0 matches outside `app/ma/config.py`) and read both redirect
    handlers and `playback/plan.py` before editing. My three sentences asserted
    an effect no shipped code produces; each is now scoped to the truth with
    the consumer plan named. The fix went into the same three places the finding
    listed (`app/long_description.md`, `README.md`, `app/config.yaml`), not just
    the file the thread was anchored on. See DEVIATIONS for the spec-vs-code
    declaration the reviewer offered as the alternative.
  - **F2 (minor, fact) — accepted and fixed.** `_is_environ_get` became
    `_environ_read` + `_is_environ_expr`, now also accepting `os.getenv(NAME)`,
    bare `getenv(NAME)` and `environ[NAME]` (`ast.Subscript` in `Load` ctx; the
    bridge's `environ[str(name)] = value` is `Store` and stays a write, not a
    read). Verified by harness, not by reading the diff: a scratch module under
    `backend/app/` with `os.environ["SUBSCRIPT_ONLY_NAME"]`,
    `os.getenv("GETENV_FORM_NAME")` and `os.environ.get("DOT_GET_NAME")` → the
    pin **fails naming all three** with file:line, where the round-1 scanner
    passed it green. The tree itself still yields 0 reads in the new forms
    (only the bridge's write), so the change is hardening exactly as the
    reviewer characterised it.
  - **F3 (minor, judgment) — accepted and fixed.** Each unresolved entry now
    carries the read form, `ast.unparse(arg)` and a reason
    (`environ.get(P + '_SUFFIX') — the name is not a literal or a same-module
    constant`; `environ[](CROSS) — CROSS is not a same-module string constant`),
    and `unresolved` and `outside` are reported in **one** assertion, so a
    single run answers "what did I have to pin?" completely.
  - **F4 (nit, judgment) — accepted and fixed** (the reviewer made it
    conditional on F3; I took both since they touch the same lines): top-level
    `ast.AnnAssign` with a string `Constant` now feeds `constants`, so
    `STREAM_BASE_URL_ENV: str = "MA_STREAM_BASE_URL"` resolves. Verified: a
    scratch `ANNO: str = "MA_BASE_URL"` read resolved to `MA_BASE_URL` (an
    option) and did **not** appear in the failures, while the dynamic
    `P + "_SUFFIX"` read in the same module still failed closed.
  - **F5 (nit, judgment) — accepted, both doc references reworded** to "the
    packaging pin test in `backend/tests/test_app_packaging.py`", per the
    `AGENTS.md` rename trap. The test function name is unchanged, so the
    reviewer's own audit (`13 passed`, the named pin) still resolves by file.
  - **Incidental fix worth flagging:** building the F2/F3/F4 harness surfaced an
    `UnboundLocalError` in my own round-1 `name` handling (the variable leaked
    across loop iterations, so a `.get()` with an unresolvable name following a
    resolvable one silently reported the *previous* name). Round 1's tests could
    not hit it — no unresolved reads existed — which is precisely why the
    negative harness was worth running against the new forms. `name` is now
    initialised per read.
  - Reviewer questions 1-4 and the "merge readiness" note recorded no other
    action; F2-F5 were explicitly shippable as-is and were taken anyway because
    each is 1-3 lines in code this unit owns.

GATES
  Code head `26f0791` (after the review fixes; the only later commit on this
  branch edits this report file and no code), `cd backend && uv run pytest -q`:
    1760 passed, 1 warning in 216.29s (exit 0)
    Baseline measured in a clean `git worktree` at develop@7d93c7f (this unit's
    changes absent, `frontend/dist` absent): `1758 passed, 1 warning in 201.26s
    (exit 0)` → +2 = the two tests added here, nothing else moved.
  Round 1 head `59d0355` was `1760 passed, 1 warning in 215.91s (exit 0)`; the
  independent reviewer's own run on that head: `1760 passed, 1 warning in
  230.59s`. `test_app_packaging.py` alone: `13 passed`.
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    136 files already formatted
  Frontend quartet: not applicable — no SPA surface, API shape, Ingress
  middleware, or static serving changed (the unit's Scope is
  `app/config.yaml`, `backend/tests/test_app_packaging.py`, and two docs files;
  the only backend-code adjacency is a test file).
  `python3 scripts/check_contract_consistency.py --unit
  .ai-dlc/app-distribution/unit-01-configuration-ui-parity.md`:
    `PASS: 6 contract-consistency finding(s) across 64 spec documents` — all
    six are pre-existing WARNs in other documents (`bridge_disabled`,
    `get_authenticated_user`, `get_homeassistant_system_user`, `image_name`,
    `ma_credentials`, `token_present`) belonging to U03/U04/U05 and the
    ha-media-player-bridge intent. The seventh finding that mentioned this unit
    (`test_every_env_var_the_backend_reads_is_a_ui_option_or_dev_only` as a
    single-file "corroboration" name) disappeared once the test landed on this
    branch — it was the forward-reference class AGENTS.md describes, and it is
    now corroborated by real code. Findings are advisory; none is a defect in
    this unit's contract, and the two spec-text problems I did build against are
    declared in DEVIATIONS above rather than fixed in `.ai-dlc/` (human-owned).

UNKNOWN — behaviour you could not explain
  - none.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "static scan" was implemented with `ast` rather than a regex, because the
    name must be resolved through a constant (DEVIATIONS 2) and `ast` is
    dependency-free like the module's existing `_block_keys`/`_block_entries`
    parsers — no new dependency (`pyproject.toml`/`uv.lock` untouched).
  - An env read whose name cannot be resolved statically is a **failure**, not a
    skip. The contract does not say; failing is the minimal choice consistent
    with "future env config cannot drift back UI-less".
  - The scanner scans `backend/app/**/*.py` as the contract says, which
    includes `app/ha_options.py`'s own `environ[str(name)] = value` — an
    assignment, not a `.get`, so it is not counted. `os.environ` passed as an
    argument (`main.py:337`, `sync/api.py:332`, `subsonic/media_api.py:247`,
    `ha/media_signing.py:139`) carries no name and is likewise not a read.
  - README keeps its terse table style (default `—`, one-line note) rather than
    copying the long_description prose verbatim; "lockstep" is read as the same
    option set and the same facts, which the pre-existing rows already
    established as the local convention.
  - The five dev-only names are a module-level frozenset
    (`DEV_ONLY_ENV_VARS`) so the next unit can see exactly what is allowlisted;
    the contract's "self-updating against the `options:` block" is honoured —
    only the five are hard-coded, the option set is parsed from
    `app/config.yaml` at test time.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (ingress allowlist): not touched; the `SONDUIT_INGRESS_ALLOWLIST` read at
    `ingress_guard.py:69` is pinned as an existing option, and the operator
    duty in `app/config.yaml`/README is unchanged.
  - B2 (full-track stream URLs require the MA queue flow): open, upstream,
    untouched. This unit makes the stream base *configurable*; it does not
    change which URL is minted, so B2's tripwire tests were not modified and
    stay green (full suite above).
  - No new blockers raised. No `needs-human`: the two spec-text defects were
    each a single stale phrase whose intent is unambiguous from the surrounding
    contract and the intent's own D6, both declared in DEVIATIONS with the
    file:line evidence for the correct reading.

## Invariants

No append to `.agent/invariants.md`. D6's rule is now enforced by a test rather
than by prose, and the two facts a future session must not undo — "the bridge
exports under the option's own name" (invariant 20) and "`MA_STREAM_BASE_URL`
defaults to `MA_BASE_URL` port + 2" (invariant 18) — are already recorded. The
pinning test is the durable artifact.
