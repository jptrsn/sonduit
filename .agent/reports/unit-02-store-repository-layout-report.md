# Phase report — unit-02 `store-repository-layout` (app-distribution, 2026-12-04)

UNIT 02 (app-distribution: Store Repository Layout — repository.yaml + Install
Docs): COMPLETE

Issue #74. Spec: `.ai-dlc/app-distribution/unit-02-store-repository-layout.md`
(intent `.ai-dlc/app-distribution/intent.md`, F7 + D1). Discipline: backend.
Base `develop` @ `631e882`.

GO/NO-GO CHECK
  What it was: the unit's frozen contract — (a) a new `repository.yaml` at the
  repository root carrying exactly `name: "Sonduit"`,
  `url: "https://github.com/jptrsn/sonduit"` and
  `maintainer: "jptrsn <jptrsn@users.noreply.github.com>"` (intent F7; `name`
  the only required key, all three set, values the D-approved defaults);
  (b) a new pinning test `test_repository_yaml_present_and_valid` in
  `backend/tests/test_app_packaging.py`, parsed in that module's existing
  dependency-free regex style, asserting the three keys are present and
  non-empty and that `app/config.yaml`'s `slug: sonduit` / `name:` are
  unchanged (D1 — the folder is NOT moved); (c) README gains an "Install on
  Home Assistant" section with the My-Home-Assistant add-repository badge/link,
  the three-step add/install flow and a pointer to `docs/install-ha.md` (U06);
  (d) `app/long_description.md` gains the same repository URL; (e) nothing else
  changes — no `app/config.yaml`, no `app/Dockerfile`, no `.github/`, and no
  existing assertion in `test_app_packaging.py` edited.
  Did you run it:        YES
  What you observed: the pin test was written FIRST and ran red on a clean
  `develop` worktree (that checkout has no `repository.yaml`) with
  `AssertionError: repository.yaml missing at the repository root — the
  Supervisor will not add this repo as an app source (intent F7)` while the
  other 13 packaging tests passed; after authoring the manifest, 14/14 pass.
  Seven mutations of the manifest each turn it red with a named reason (key
  deleted ×3, value emptied, value altered, trailing slash, extra key), and two
  mutations of `app/config.yaml` (slug drift, app name drift) turn the D1 lines
  red — restored byte-identical each time. `git diff -U0 | grep -c '^-[^-]'`
  returns **0**: the diff is additions only. Full backend trio green (tails
  below); `app/` diff is `long_description.md` only, no `config.yaml`/`Dockerfile`
  hunks, nothing under `.github/`.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Wrote `test_repository_yaml_present_and_valid` before the manifest existed
    and ran `uv run pytest -q tests/test_app_packaging.py` → `1 failed, 13
    passed` naming the missing file. That is build step 1 (failing pin test
    first) and completion criterion 2's red-before-authoring evidence.
  - Re-ran the same test in a **clean worktree of `develop`**
    (`git worktree add /tmp/sonduit-base-74 develop`, only this module copied
    in, so `repository.yaml` was genuinely absent rather than deleted in my
    working tree) → `1 failed, 1760 passed` in the full suite. The red is the
    missing artifact, not a side effect of my own checkout.
  - Authored `repository.yaml` (the three frozen keys verbatim, quoted values,
    WHY comments) → `14 passed`.
  - Negative harness on the manifest (completion criterion 2's
    "fails red when a key is removed", driven through the test rather than
    eyeballed): deleted `maintainer:` → `repository.yaml maintainer is missing
    or empty`; deleted `name:` → `…name is missing or empty`; deleted `url:` →
    `…url is missing or empty`; `name: ""` → `…name is missing or empty`
    (empty is not "non-empty"); `name: "Sonduit Store"` → `repository.yaml name
    must be 'Sonduit', got 'Sonduit Store'`; `url` with a trailing slash →
    `…url must be 'https://github.com/jptrsn/sonduit', got
    'https://github.com/jptrsn/sonduit/'`; appended `slug: sonduit` →
    `unexpected keys in repository.yaml: ['slug']`. Restored → 1 passed and
    `diff` against the pre-harness copy byte-identical.
  - Harness self-check (AGENTS.md negative-result rule) inside the test: the
    three required keys are asserted present/non-empty **before** the
    "no extra keys" assertion, so the absence claim cannot pass by the parser
    having read nothing. Corroborated externally too: the same parser
    (`_top_level_entries`) reads `app/config.yaml`'s `image` and cross-checks
    the registry path against `url`, so a green run also proves the parser
    parsed a second, structurally different file (comments, nested `map:`/
    `options:` blocks) correctly — proven by mutation: setting
    `image: ghcr.io/otherowner/sonduit` fails with
    `repository.yaml url must be the clone URL matching app/config.yaml image
    'ghcr.io/otherowner/sonduit'`, and commenting the `image:` line out fails
    with `image key missing from app/config.yaml`.
  - D1 lines verified by mutation, not by reading: `slug: sonduit-app` →
    `app/config.yaml slug must stay 'sonduit' (D1)`; `name: Sonduit HA` →
    `app/config.yaml name must stay 'Sonduit' (D1)`. Both restored
    byte-identical (`app/config.yaml` shows **no** diff in the final tree).
  - Read the primary source rather than trusting the spec's phrasing for the
    manifest shape: HA apps docs "Create an app repository → Repository
    configuration" — `repository.yaml` required at the root; `name` required,
    `url` (homepage) and `maintainer` (contact) optional, exactly the three the
    frozen contract sets. The same page documents the my.home-assistant.io
    link tip this unit's badge implements ("generate a my.home-assistant.io
    link for your users to do this with the click of a button in your readme").
  - Checked the docs' install wording against what I put in the README: the
    store flow is Supervisor/store → paste the repository URL → Save, then
    install the section that appears — which is what steps 1-3 say (with the
    Settings → Apps → ⋮ → Repositories path users actually see).
  - Confirmed the badge and redirect URLs are live, not dead paths:
    `https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg`
    → HTTP 200, and
    `https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjptrsn%2Fsonduit`
    → HTTP 200 (the redirect target is a JS-served page, so 200 with no
    `Location` is the expected shape for this host).
  - Confirmed the README/long_description claims match the repo's real state
    (per the PR #80 lesson about shipping a spec sentence unverified): queried
    GitHub — `private: false`, `default_branch: develop` — so the README does
    **not** claim repo visibility is outstanding, and probed
    `https://ghcr.io/v2/jptrsn/sonduit/manifests/latest` anonymously → 401, i.e.
    no public image yet. The availability note therefore says plainly that the
    store entry cannot install until U03 publishes the image and the package is
    made public (intent F10 / the distribution-duties issue), and points at
    Compose for anyone wanting to run it today.
  - Confirmed additive-only: `git diff -U0 | grep -c '^-[^-]'` → `0`, and the
    13 pre-existing packaging tests pass **unmodified** on this head
    (`14 passed` = 13 + the new one; the same module at `develop` reports
    `13 passed`). `test_dockerignore_keeps_dev_host_state_out_of_the_build_context`,
    the four option/schema pins, the U1 env-read pin and the CMD/entrypoint
    pins are untouched.
  - `python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/app-distribution/unit-02-store-repository-layout.md` →
    `PASS: 6 contract-consistency finding(s) across 64 spec documents`, the
    same six pre-existing WARNs U01 reported (`bridge_disabled`,
    `get_authenticated_user`, `get_homeassistant_system_user`, `image_name`,
    `ma_credentials`, `token_present`) — none in this unit's contract, none
    naming a test that does not exist on this branch.

NOT VERIFIED — implemented but not exercised, and why
  - **NOT VERIFIED (human): adding `https://github.com/jptrsn/sonduit` in a
    real HA instance shows a "Sonduit" store section.** This is the unit's own
    NOT VERIFIED line and the criterion the manifest exists for. It needs a
    HAOS/Supervised instance and — because the Supervisor pulls the image
    anonymously — U03's published image plus a public ghcr package (intent
    F10). Both are outside this unit; the live check belongs to the
    distribution-duties issue and U06's runbook. Not BLOCKED: the observable-in-
    tests part of the criterion (the manifest's presence, exact keys and their
    coupling to `config.yaml`) is pinned and mutation-proven above.
  - The README's rendered appearance on GitHub (badge image + link) and
    `app/long_description.md`'s rendering on the app store page: no markdown
    gate exists in this repo (unit-06's Scope records the same) and the store
    page is only reachable from an installed app. Reviewed by reading the
    source; the two URLs inside the badge were HTTP-checked (above) but the
    rendered card was not.
  - That HA's Supervisor accepts the quoted YAML scalar style (`name:
    "Sonduit"`) the frozen contract specifies: it is ordinary YAML and the
    docs' own example is unquoted, so this is a formatting choice from the
    contract, not an assumption about the parser. Visible only in an install
    (see the first entry).
  - `docker build` / `docker compose up` and the live HA/MA smoke
    (`docs/ha-bridge.md`): manual (human) work under the tests-only device
    policy (2026-10-12); never exercised in this run. The README's Compose
    instructions are unchanged from what is documented today.
  - The `docs/install-ha.md` pointer is a forward reference on purpose: that
    file is U06's frozen deliverable and does not exist yet. The README names it
    as landing with U06 rather than linking it as a live relative path, so no
    dead link is created. Not exercised because U06 has not been built.

DEVIATIONS — anything not done as the unit specified
  - **The pin asserts exact values and an exact key set; the contract asked for
    "present and non-empty".** The frozen wording is "the three keys are
    present and non-empty". A presence-only test passes with `name: "x"` or
    with `url` repointed at a fork, which is the failure this unit exists to
    prevent (intent F7: the repository ID is the SHA-1 of that URL). I kept the
    presence/non-empty assertions (and their order, so the harness guard is
    real) and added value-equality against a `REPOSITORY_MANIFEST_KEYS`
    constant plus "no unexpected top-level keys". The extra strictness is
    additive: the contract's own assertion still runs first. If the maintainer
    wants presence-only, deleting the two extra assertions is the whole change.
  - **One extra corroboration beyond the contract, and it is a coupling I chose
    rather than a frozen rule.** The contract pins `slug`/`name` in
    `app/config.yaml` (the D1 documentation lines). I added a cross-check that
    `repository.yaml` `url` matches the owner in `app/config.yaml` `image`
    (`ghcr.io/<owner>/sonduit`), because a repo move or image rename on one
    side alone would otherwise ship a store entry whose image cannot be pulled.
    Consequence a reviewer should weigh: if the image is ever renamed without
    moving the repo (or U03's build changes the registry path), this test fails
    and both files must move together. Mutation evidence above; a commented-out
    `image:` also fails it (`image key missing from app/config.yaml`), which is
    deliberate — the store path has no image to pull in that state.
  - **README placement: a new top-level "Install on Home Assistant" section
    above "Running", rather than editing the existing "As a Home Assistant App
    (the real target)" subsection.** The contract says README "gains" the
    section and that "Compose/dev usage stays as documented today"; the existing
    subsection is the option table, which is the thing U06's runbook will
    eventually carry. Placing the install flow before it keeps the store path
    first (F7's "make it one step") and left every existing line untouched
    (0 deleted lines). The overlap with U06's README contract (which "links this
    doc") is deliberate sequencing between the two units, not something to
    resolve in this diff — U06 replaces the `docs/install-ha.md` mention with a
    link when its doc lands.
  - **The manifest carries WHY comments; the contract specifies only the three
    keys.** `repository.yaml` is read by the Supervisor and by the new test, and
    this repo's convention (in `app/config.yaml`) is to comment the load-bearing
    key in place. Comments do not affect YAML parsing; if a reviewer prefers a
    bare file, the comment block is deletable without touching the keys.
  - `app/long_description.md` gained a new `## Installing` section instead of a
    sentence appended to the existing prose. Same reason as above: additive, and
    the store page renders headings.
  - No test pins README or `long_description` prose. The contract names exactly
    one test, the repo has no markdown gate (unit-06 Scope says doc presence is
    "reviewed, not tested"), and grepping `backend/tests/` for
    `README|long_description` finds only a docstring mention — so I did not
    invent a doc pin the contract does not ask for.

GATES
  Code head is the commit adding `repository.yaml`, the docs sections and the
  one test; the only later commit on this branch adds this report file and
  touches no code.
  `cd backend && uv run pytest -q`:
    1761 passed, 1 warning in 199.98s (0:03:19) — exit 0
    (the warning is the pre-existing `fastapi/testclient.py` Starlette
    deprecation notice, present at `develop` too)
    Baseline measured in a clean `git worktree` at develop@631e882 with only
    this test module copied in: `1 failed, 1760 passed` — the failure being the
    new pin with no manifest. At `develop` with the module unmodified: `13
    passed` for `tests/test_app_packaging.py`; on this head: `14 passed`.
    → +1 test, nothing else moved.
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    136 files already formatted
  Frontend quartet: not applicable — no SPA surface, API shape, Ingress
  middleware, or static serving changed. The unit's Scope is `repository.yaml`,
  `backend/tests/test_app_packaging.py`, `README.md` and
  `app/long_description.md`; the only backend-code adjacency is a test file.
  `python3 scripts/check_contract_consistency.py --unit
  .ai-dlc/app-distribution/unit-02-store-repository-layout.md`:
    `PASS: 6 contract-consistency finding(s) across 64 spec documents` — all
    six pre-existing WARNs in other documents (U03/U04/U05 and
    ha-media-player-bridge), as U01 reported. Advisory; none is a defect in this
    unit's contract.

UNKNOWN — behaviour you could not explain
  - none. (The one thing I could not check from here — what the Supervisor
    actually does with the manifest — is in NOT VERIFIED rather than guessed at.)

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "the same dependency-free regex style already used for `config.yaml`" → a
    `_top_level_entries` helper alongside `_block_keys`/`_block_entries`,
    regex-only, stdlib-only, no `yaml` import (`pyproject.toml`/`uv.lock`
    untouched). `repository.yaml` is a flat mapping, so it needs no block
    parser; comments and blank lines are skipped the way the existing parsers
    skip them, and surrounding quotes are stripped so the frozen quoted values
    compare equal to the unquoted constants.
  - "exactly these keys" is enforced as "no unexpected top-level keys" rather
    than left to review. Minimal reading of the frozen contract's word.
  - The D1 lines ("Assert `slug: sonduit` and `name:` in `app/config.yaml` are
    unchanged") are read as: pin the two values, and say in the test that they
    document the folder staying `app/` rather than the slug. `app/config.yaml`
    `name:` is `Sonduit` today, so pinning it to that value is how "unchanged"
    becomes testable; nothing under `app/` moved.
  - README step 3 points at the in-repo option table for values and names
    `docs/install-ha.md` (U06) for the runbook, since the contract asks for a
    "pointer to `docs/install-ha.md` (U06) for the option values" and that file
    does not exist yet. The pointer is textual, not a markdown link, so no dead
    relative link ships.
  - The badge alt-text uses HA's own "add app repository" phrasing and the
    badge SVG the my.home-assistant.io link generator emits for this redirect.
  - "three-step add/install flow" → Add the repository / Install / Configure,
    which is the flow the docs page describes (paste URL → Save → install).

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (ingress allowlist): not touched; the option table row and its operator
    duty are unchanged, and `docs/install-ha.md` (U06) is where the allowlist
    value gets its recommended first-install value.
  - B2 (full-track stream URLs require the MA queue flow): open, upstream,
    untouched; its tripwire tests were not modified and stay green in the full
    suite above. B3: untouched.
  - No new blockers raised; no `needs-human`. Nothing in the frozen contract was
    unimplementable: `repository.yaml` was absent, the README had no HA-install
    section, `long_description.md` had no repository URL and the module had no
    manifest pin (all four re-verified at `631e882` before starting), and the
    `Depends on: #73` (U01) is closed completed with #80 merged into `develop`.
  - FINDINGS (not fixed, adjacent, reported per AGENTS.md "stay in scope"):
    1. `.agent/invariants.md` has no invariant for `repository.yaml`, so the
       durable rule currently lives only in the test and this report. Candidate
       for the maintainer if one is wanted (the WHAT: the root manifest's three
       keys and their coupling to `app/config.yaml` `image`; the WHY: the
       repository ID is a hash of `url`, so drift silently forks the store
       source). I did not append one: per AGENTS.md `invariants.md` is
       human-owned, and this unit established no must-not-undo rule beyond
       F7/D1, which the intent already records.
    2. `docs/install-ha.md` is referenced by README (this unit) and will
       reference back (U06); if U06 renames it, two README lines need updating.
       Flagging so the rename is not missed.
    3. `README.md` "As a Home Assistant App (the real target)" still says
       "Point the Supervisor at this repo's add-on source" without noting the
       image is unpublished. Left verbatim (the contract requires existing
       content preserved byte-for-byte); the new section's availability note
       carries the caveat instead. U06's README link can reconcile the wording.

## Invariants

No append to `.agent/invariants.md` — see FINDINGS 1 for the candidate and the
reason it is the maintainer's call. The durable artifact from this unit is
`test_repository_yaml_present_and_valid`.
