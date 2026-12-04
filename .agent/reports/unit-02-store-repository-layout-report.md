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
    'ghcr.io/otherowner/sonduit'` (round-0 wording; the assertion message now
    reads "url (the store homepage) must name the same GitHub project as
    app/config.yaml image …" after round 1 F1 — the assertion itself is
    unchanged), and commenting the `image:` line out fails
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
    with `url` repointed at a fork. I kept the presence/non-empty assertions
    (and their order, so the harness guard is real) and added value-equality
    against a `REPOSITORY_MANIFEST_KEYS` constant plus "no unexpected top-level
    keys". (Round 0 justified this by the repository-ID mechanism; see Review
    round 1 F1 — that mechanism belongs to the operator-typed string, so the
    justification is now "the frozen value is the store homepage and must stay
    the project's real one", which is the reviewer's own conclusion. The
    strictness itself stands.) The extra strictness is
    additive: the contract's own assertion still runs first. If the maintainer
    wants presence-only, deleting the two extra assertions is the whole change.
  - **One extra corroboration beyond the contract, and it is a coupling I chose
    rather than a frozen rule.** The contract pins `slug`/`name` in
    `app/config.yaml` (the D1 documentation lines). I added a cross-check that
    `repository.yaml` `url` matches the owner in `app/config.yaml` `image`
    (`ghcr.io/<owner>/sonduit`), because a repo move or image rename on one
    side alone leaves the store listing linking to a repo that is not where the
    app's image comes from. (Round 0 called this "a store entry whose image
    cannot be pulled", which confused the display link with the pull path — see
    Review round 1 F1; the coupling and its mutation evidence are unchanged.)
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
  one test; later commits on this branch add this report file and the round-1
  review revisions, and the round-1 revisions touch no product code (a comment
  block, the docstring/parser of the pin's own helper, its assertion messages,
  and README/`long_description` prose).
  `cd backend && uv run pytest -q`:
    1761 passed, 1 warning in 218.65s (0:03:38) — exit 0 (re-run at the round-1
    head; unchanged count — round 1 added assertions inside
    `test_repository_yaml_present_and_valid`, not a new test)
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
       keys and their coupling to `app/config.yaml` `image`; the WHY, corrected
       in round 1: the manifest `url` is the store listing's homepage, while the
       identifier that keys an installed source is a hash of the string the
       operator **types** — so the drift worth guarding is homepage/image
       incoherence in this file, and URL exactness in the README). I did not
       append one: per AGENTS.md `invariants.md` is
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

## Review round 1

Reviewer: independent agent on head `62f2206eb839`, verdict **CHANGES REQUESTED**
(one major, two minors). All three findings were reproduced against the primary
source *before* acting, per AGENTS.md ("verify claims against the code"), and all
three were accepted. No finding was rebutted.

- **F1 (major, fact): accepted and fixed (this commit).** The reviewer is right
  and my WHY was wrong. I verified the owning implementation myself at
  `home-assistant/supervisor` `2026.11.0`: `supervisor/store/utils.py:12-15`
  `get_hash_from_repository` = `sha1(name.lower())[:8]`; `store/repository.py:64-68`
  `_create_custom` calls it on `repository` — **the string the operator typed in
  the add-repository dialog** — and hands that same string to
  `RepositoryCustom(...)` → `store/repository.py:269-275` → `GitRepo(coresys,
  local_path, url)`, which `store/git.py:39` parses with `RE_REPOSITORY` and uses
  for `clone()`/`_sync_origin_remote_url`. The manifest never enters the clone
  path. `store/repository.py:95-97` `Repository.url = self.data.get(ATTR_URL,
  self.source)` — this key is the **store listing's homepage link**, falling back
  to the typed source; it reaches the UI at `api/store.py:171` and nothing else.
  So a repointed manifest `url` is a wrong store link, not a silently forked
  source. Fixed the comment blocks in `repository.yaml` and
  `backend/tests/test_app_packaging.py` (the constant above `REPOSITORY_MANIFEST_KEYS`
  and the corroboration comment), and reworded the corroboration's failure
  message to "must name the same GitHub project as … image" instead of "the clone
  URL matching … image", because the manifest `url` is not a clone URL. The keys
  and the pins are kept exactly as the reviewer recommended: `url` remains the
  D-approved frozen value and the project's real homepage, and the `image`
  coupling stays as a cheap owner-consistency check with a *correct* rationale
  (a one-sided owner rename desynchronises the store link from the pull source —
  a real defect, just not "the image cannot be pulled").
  - **Spec mismatch recorded here rather than fixed in `.ai-dlc/`** (human-owned,
    `AGENTS.md`): the sentence was inherited verbatim from the frozen contract at
    `.ai-dlc/app-distribution/unit-02-store-repository-layout.md:26-27` — "A
    changed `url` changes the Supervisor's repository ID — it must match the
    actual clone URL users add" — which itself traces to intent F7
    (`.ai-dlc/app-distribution/intent.md:159-164`, "the repository ID is the
    first 8 chars of SHA-1 of the **source URL**", cited to
    contributors.home-assistant.io). The Supervisor's code says the hashed input
    is the operator-typed source string, not the manifest's `url` key. Both
    readings are named; the code was chosen. The intent's own D1 cites
    contributors.home-assistant.io too, so this is a docs-prose imprecision the
    elaboration inherited — one sentence in two files, not a contract fork, and
    therefore not `needs-human`.
  - **The correction strengthens, not weakens, two other lines of this PR.** The
    README/`long_description` "paste, don't retype" instruction is the
    load-bearing one (F1's own observation), and F3's correction is what keeps it
    honest rather than over-strict.
- **F2 (minor, fact): accepted and fixed (this commit).** Reproduced locally
  first: `{'name': 'Sonduit" # store name', 'url': 'https://x/y'}`, exactly as the
  reviewer showed, and my docstring's "comments … skipped" claim was false for
  trailing comments. I did **not** take the reviewer's suggested regex verbatim:
  `(?:#.*)?$` cuts at any `#`, so `maintainer: "a#b" # contact` would parse as
  `a` — a *false-red on a value the frozen contract could legitimately contain*
  (an email-style contact can carry a `#`). The shipped parser is quote-aware: a
  quoted value is opaque, and a bare value's trailing comment must be preceded by
  whitespace (matching YAML's own rule and the `(#.*)?$` tolerance of the
  `_block_keys`/`_block_entries` this module already uses). Verified by mutation,
  not by reading the diff:
  - reverting the regex to round-1's `(?:\s+\#.*)?\s*$`-less form → the new
    **in-test self-check** fails naming the symptom
    (`parser self-check failed: {'name': '"Sonduit" # store name', …}`), which is
    what makes this a settled behaviour rather than an untested docstring claim;
  - `url: "…" # canonical clone URL` (the exact edit F1 invites) → **passes**;
  - `maintainer: "jptrsn#1 <…>"` → fails on the **value**
    (`must be 'jptrsn <jptrsn@users.noreply.github.com>', got
    'jptrsn#1 <jptrsn@users.noreply.github.com>'`), i.e. the `#` survived parsing
    and the pin reported the real cause;
  - `url:` line deleted → still `repository.yaml url is missing or empty`, so the
    round-1 red-on-removal evidence still holds.
  Everything restored byte-identical (`restored: True`).
- **F3 (nit, judgment): accepted and fixed (this commit).** The reviewer's
  correction matches the code I read at the same time — `name.lower()` precedes
  the SHA-1 — so "a re-typed variant is a different repository" was false for a
  case-only variant. Both README step 1 and the `long_description` sentence now
  say capitalisation is free and name what actually forks the source: the
  trailing slash and the `#branch` suffix. The `#branch` claim is verified, not
  remembered: `supervisor/validate.py:63`
  `RE_REPOSITORY = ^(?P<url>[^#\s]+)(?:#(?P<branch>[\w\-./]+))?$`, so `#branch`
  is stripped before the clone and stays in the hashed string. Intent F7's
  non-goals park the `#branch` beta channel, so the README warns rather than
  documents it.
- **Reviewer answers adopted as written:** keep "no extra keys" (the contract's
  own words), keep the `image` corroboration with the corrected rationale, and
  the `supervisor_add_addon_repository` badge variant stays because that is what
  my.home-assistant.io serves and the contract names it verbatim. The reviewer's
  independent runs matched my reported gate tails exactly (1761 passed / 14
  passed / ruff clean / 136 formatted / contract-check PASS with the same 6 WARNs),
  so no gate evidence needed re-litigating.
- **GATES re-run tails (this head):** `cd backend && uv run pytest -q` → see the
  GATES section below (updated); `uv run ruff check .` → `All checks passed!`;
  `uv run ruff format --check .` → `136 files already formatted`.
- **OBSERVED additions:** the four mutations listed under F2 above, and the
  `home-assistant/supervisor` `2026.11.0` source reads under F1 (`store/utils.py`,
  `store/repository.py`, `store/git.py`, `store/validate.py`, `validate.py`,
  `api/store.py`) — read from the pinned-version raw sources, not docs prose.
