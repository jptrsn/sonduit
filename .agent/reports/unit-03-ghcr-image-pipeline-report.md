# Phase report — unit-03 `ghcr-image-pipeline` (app-distribution, 2026-12-04)

UNIT 03 (app-distribution: ghcr Image Pipeline — builder Actions on Tag Push): COMPLETE

Issue #75. Spec: `.ai-dlc/app-distribution/unit-03-ghcr-image-pipeline.md`
(intent `.ai-dlc/app-distribution/intent.md`, D2 + F8 + F10). Discipline: backend.
Base `develop` @ `c17266f`.

GO/NO-GO CHECK
  What it was: the unit's frozen contract — (a) a new
  `.github/workflows/build-image.yaml` named `Build image`, triggered on a
  `v*` tag push and on `workflow_dispatch`, modelled on
  `home-assistant/apps-example` `build-app.yaml`, with `if: github.repository
  == 'jptrsn/sonduit'` on every job, a `prepare` job (checkout +
  `home-assistant/actions/helpers/info@07f46fd2…` with `path: "./app"`, the
  image/version/architectures/name/description/url outputs, `image_name` and
  `registry_prefix` derived by the two pinned shell expansions), a
  `prepare-matrix` job on `prepare-multi-arch-matrix@2026.09.0`, a `build`
  job (matrix from the prepared matrix, `fail-fast: false`, checkout with
  `persist-credentials: false`, `build-image@2026.09.0` with root context + the
  Dockerfile pointed at `app/Dockerfile`, ghcr.io, `secrets.GITHUB_TOKEN`,
  version + `latest` tags, the four io.hass labels, `push: true`, version =
  the config version), a `manifest` job on
  `publish-multi-arch-manifest@2026.09.0`, `contents: read` + `packages:
  write` + `id-token: write` on the two jobs that touch GHCR, and a
  **version-guard** step in `prepare` before any output is consumed; (b) a new
  stdlib-only `scripts/test_build_workflow.py` in the discipline of
  `scripts/test_factory_gate.py` that pins all of it and fails red on each
  missing element; (c) exactly one added step in `CI / gates`
  (`working-directory: .`, `run: python3 scripts/test_build_workflow.py`) plus
  one truthful header-comment line, with every job name and the
  `factory-tests` needs-list unchanged; (d) a docstring-only edit to
  `backend/tests/test_app_packaging.py` retiring the "The builder does not
  exist in this repo" premise while keeping the manual/compose rationale and
  every existing pin.
  Did you run it:        YES
  What you observed: the shape test was written FIRST and ran red with
  `.github/workflows/build-image.yaml does not exist — the workflow that
  publishes ghcr.io/jptrsn/sonduit is missing entirely`; after authoring the
  workflow it reports `ALL PASS` (exit 0) over 88 named assertions. A
  44-case mutation harness (in /tmp, not committed) flipped **every** frozen
  element individually and each one turned the matching assertion red with
  exit 1, then the tree was restored byte-identical and green. The version
  guard's shell was executed directly (not eyeballed): matching tag → exit 0;
  `v1.0.1` vs config `1.0.0` → exit 1 with a `::error::` naming the file and
  key; `v1.0.0-rc1` → exit 1; `workflow_dispatch` → exit 0 on the config
  version. Full backend trio green (tails below), 1761 passed — the same count
  as `develop`, because the only test-module change is a docstring.

  Two additions came from the first review round: a workflow-level
  `permissions:` assertion (a reviewer showed top-level `write-all` stayed
  green) and a normalize-`env:`-binding set plus a dispatch-arm `exit 0` pin
  (my own re-run of the harness found the dispatch comparison and the `env:`
  bindings were existence-only). The normalize step now reads the five
  helpers/info values through `env:` rather than inline `${{ }}` — shell
  metacharacters in `app/config.yaml` no longer execute in `prepare`.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Wrote `scripts/test_build_workflow.py` before the workflow existed and ran
    `python3 scripts/test_build_workflow.py` → one red line naming the missing
    file, exit 1. That is build step 1 (red first) and the precondition for
    every claim below.
  - Authored `build-image.yaml` → `ALL PASS`, exit 0. Then ran the same script
    a second time in the same pass (the unit's step-4 requirement that the new
    script also run standalone) → `ALL PASS`.
  - Read the three pinned action manifests at their pinned refs rather than
    trusting the spec's prose, and that is what found the contract's one wrong
    input name:
    `curl raw.githubusercontent.com/home-assistant/builder/2026.09.0/actions/build-image/action.yml`
    lists `arch, build-args, cache-gha, cache-gha-scope, cache-image-tag,
    container-registry, container-registry-password, container-registry-username,
    context, cosign*, file, image, image-tags, labels, load, push,
    skip-existing, version` — **no `dockerfile` key** — and its Set-build-options
    step does `if [ -z "${FILE_INPUT}" ]; then echo file="${CONTEXT}/Dockerfile"`.
    So `dockerfile: "app/Dockerfile"` would be silently dropped by GitHub and the
    build would ask for `./Dockerfile`, which does not exist in this monorepo.
    Same reads corroborated: `helpers/info@07f46fd2…` publishes
    `architectures/image/version/name/slug/description/url`;
    `prepare-multi-arch-matrix@2026.09.0` emits `{arch, os, image}` with
    `os` = `ubuntu-24.04` / `ubuntu-24.04-arm` and `image` =
    `<registry-prefix>/<arch>-<image-name>`;
    `publish-multi-arch-manifest@2026.09.0` takes
    architectures/container-registry-password/image-name/image-tags/registry-prefix.
    Also read `home-assistant/apps-example` `build-app.yaml` in full as the F8
    template (guard, normalize block, label set, permissions).
  - **Executed the version guard's shell** (extracted from the YAML the way
    Actions runs it, `CONFIG_VERSION` set to the JSON-quoted `"1.0.0"` that
    `helpers/info` actually emits via `yq -o=json`) and observed:
    `v1.0.0` → `rc=0, "Tag v1.0.0 matches the app/config.yaml version 1.0.0."`;
    `v1.0.1` → `rc=1` with
    `::error::Tag 'v1.0.1' does not match version '1.0.0' in app/config.yaml. Bump that version key to '1.0.1' …`;
    `v1.0.0-rc1` → `rc=1`; `workflow_dispatch` → `rc=0` on the config version.
    The quote-stripping lines are load-bearing and were only added because the
    quoted form was verified from the action's own source: without them every
    tag push compares `1.0.0` against `"1.0.0"` and fails.
  - **Executed the `normalize` block** with the same substitution and observed
    `GITHUB_OUTPUT` receive `image=ghcr.io/jptrsn/sonduit`,
    `image_name=sonduit`, `registry_prefix=ghcr.io/jptrsn`, `version=1.0.0`,
    `name=Sonduit`, `description=…`, and **no** `url` key when helpers/info
    emits `null` (which is this repo's case — `app/config.yaml` has no `url`),
    plus `url=…` when it does not. That is the evidence that the manifest target
    is `ghcr.io/jptrsn/sonduit:1.0.0` + `:latest`, i.e. what F10's human check
    expects.
  - Negative harness, 44 mutations re-run against this head after the
    review-round edits (each mutation written, the script run, the file restored),
    one element at a time, each asserted to turn
    a *named* assertion red and exit 1 (full list in the PR description):
    the guard neutralised on each of the four jobs (4 cases), `v*` tags dropped,
    `workflow_dispatch` dropped, helpers/info pinned to a wrong SHA / floated on
    a tag, each builder action floated or bumped, `path: "./app"` dropped /
    repointed, `context` → `./app`, the Dockerfile input deleted / pointed at
    `./Dockerfile` / spelled `dockerfile:`, registry off ghcr.io, the guard step
    deleted / its message gutted / its dispatch arm removed / its
    `steps.info.outputs.version` source replaced / its `#v` strip removed / its
    `exit 1` turned into `true` / it moved after the outputs are produced,
    `fail-fast` dropped, the matrix hard-coded, `latest` dropped from the build
    and from the manifest tags, each of the four io.hass labels dropped, `push`
    off, `version` pointed at the tag, `build` needing only prepare-matrix,
    `persist-credentials: true`, `runs-on` pinned off the matrix, `image_name` /
    `registry_prefix` / the `version` output / `build_matrix` each deleted,
    each GHCR permission dropped on each of the two jobs, a fourth permission
    added on each, `packages: write` granted to `prepare`, `id-token: write`
    granted to `prepare-matrix`, `GITHUB_TOKEN` swapped for a PAT on each job, the workflow-level
    `permissions:` default widened to `write-all` / given `packages: write` (NEW —
    the gap review finding #2 exposed), a normalize `${{ }}` re-injected into the
    run body and an `env:` binding dropped (NEW — closes review finding #3), the
    dispatch arm's comparison target renamed and its `exit 0` turned to `true`,
    `manifest` no longer needing build, each manifest input dropped, the CI step
    deleted / its run line swapped / run from the wrong directory, the ci.yaml
    header claim removed, the `gates` job renamed, `e2e` dropped from
    `factory-tests`' needs, and the whole workflow deleted → `ALL NEGATIVE DEMOS
    PASS`, and the restored tree re-ran `ALL PASS` (rc=0).
  - Harness self-check inside the shape test (AGENTS.md negative-result rule),
    and it caught a real harness bug while I was writing it: the parser was
    blind to `uses:` values because a pinned ref carries a `# 2026.11.0` comment,
    and blind to step fields on the `- name:` line. Both were fixed after the
    self-check showed `4 refs` where 6 exist and empty step names; the
    self-check now asserts the four jobs parse, that `uses:` refs are visible
    (6), that `app/config.yaml` is readable (version 1.0.0 / image
    ghcr.io/jptrsn/sonduit), and that the two pinned shell expansions really do
    yield `ghcr.io/jptrsn` + `sonduit` for the real config value — so an absence
    claim cannot pass by the harness reading nothing.
  - `python3 -c "yaml.safe_load(...)"` on all three workflow files → all parse,
    and the parsed `build-image.yaml` shows exactly the four jobs, the two
    triggers, `permissions: {contents: read}` at workflow level, the three
    permissions on `build`/`manifest` only, and the build step's `with:` map
    (`context: "."`, `file: app/Dockerfile`, `container-registry: ghcr.io`,
    `push: true`, `image-tags` = version + latest). This is a local sanity check
    only — PyYAML is not a backend dependency and the shape test deliberately
    does not import it.
  - `git diff -U0 .github/workflows/ci.yaml | grep -c '^-[^-]'` → **0** deleted
    lines and 17 added: the ci.yaml change is additions only. The four job names
    and `needs: [gates, frontend, e2e]` still match (the shape test asserts both,
    and a mutation that renames `gates` or drops `e2e` turns them red).
  - `uv run pytest -q tests/test_app_packaging.py` → `14 passed` (14 = the count
    at `develop`; the file's only change is its module docstring), and
    `test_dockerfile_carries_io_hass_labels`,
    `test_dockerfile_version_label_matches_config_version`, the CMD/options-bridge
    pin, the `.dockerignore` pin, the option/schema pins and the U01 env-read pin
    all pass unmodified.
  - `python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/app-distribution/unit-03-ghcr-image-pipeline.md` →
    `PASS: 5 contract-consistency finding(s) across 64 spec documents` — five
    pre-existing WARNs in other documents (`bridge_disabled`,
    `get_authenticated_user`, `get_homeassistant_system_user`, `ma_credentials`,
    `token_present`), none naming this unit. (U01/U02's report quoted six,
    including `image_name`; that WARN no longer fires because the checker
    excludes `reports/` — `check_contract_consistency.py:50` — so the
    `image_name` mentions in earlier reports no longer corroborate it. The name
    is still right on the primary sources: the builder's
    `prepare-multi-arch-matrix/action.yml` names its input `image-name` and
    `apps-example` names its job output `image_name`, so it is not drift.)
  - `python3 scripts/test_factory_gate.py` → `ALL PASS` (the neighbouring step I
    must not disturb).
  - **Red-before-artifact proven outside my own checkout** (the U02 precedent, so
    the red cannot be an artefact of deleting a file I had just written):
    `git worktree add /tmp/sonduit-base-75 develop` — a clean `develop` @
    `c17266f`, which has no `build-image.yaml` — with only
    `scripts/test_build_workflow.py` copied in → the single FAIL line naming the
    missing workflow, exit 1; and `uv run pytest -q tests/test_app_packaging.py`
    there → `14 passed`, the pre-existing pin count at `develop`. Worktree removed
    afterwards; `git worktree list` shows only the main checkout.

NOT VERIFIED — implemented but not exercised, and why
  - **NOT VERIFIED (human, distribution-duties issue #79): pushing tag `v1.0.0`
    produces `ghcr.io/jptrsn/sonduit:1.0.0` + `latest` for amd64 and aarch64, and
    anonymous `docker pull` works after the package is made public (F10).** This
    is the unit's own NOT VERIFIED line and the criterion the workflow exists
    for. It needs a real tag push, a runner with docker/buildx, and the package
    visibility flip — all human work under the tests-only verification policy
    (2026-10-12), and U06's runbook plus #79 own the first real publish. Not
    BLOCKED: the observable-in-tests part (the frozen shape, its pins, its
    guards, and the shell blocks' actual output) is pinned and mutation-proven
    above.
  - The workflow is never executed in this PR: GitHub has not run a single step
    of `build-image.yaml`. The YAML is pinned-and-reviewed, parsed locally, and
    its two `run:` blocks were executed standalone with substituted inputs — but
    no Actions runtime has evaluated the `${{ }}` expressions, resolved the
    matrix, or authenticated to GHCR. In particular the `secrets.GITHUB_TOKEN`
    GHCR login path (docker/login-action inside the builder) and the cosign
    signing/`id-token` flow are untested here; they are the builder's own
    documented behaviour at 2026.09.0.
  - `docker build` / `docker compose up` and the live HA/MA smoke: manual
    (human) work, never exercised in this run. `app/Dockerfile`,
    `app/config.yaml`, `docker-compose.yml` and `.dockerignore` are untouched, so
    the supported manual path is exactly what unit-01 verified.
  - The `helpers/info` JSON-quoting behaviour (`"1.0.0"`, `null` for an absent
    `url`) was read from the action's source at the pinned SHA and simulated
    faithfully in bash, but not observed from a live Actions run. If the action
    ever emits unquoted values, the guard's quote-strip is a no-op
    (`${x#"\""}` leaves an unquoted string alone) and the comparison still
    works — verified by the same local runs with unquoted inputs.
  - Whether GitHub accepts `on:` with the exact tag pattern in a fork context:
    the fork guard is `if:`-level (the apps-example shape) and was verified only
    as YAML text plus the shape test, not by running a fork.
  - `manifest`'s `if:` event-name conjunction: reviewed and parsed, never
    executed. It exists so a trigger added to `on:` later cannot reach the
    registry implicitly; on today's two triggers it is always true.

DEVIATIONS — anything not done as the unit specified
  - **The contract's `dockerfile: "app/Dockerfile"` is authored as
    `file: "app/Dockerfile"`.** This is the one substantive correction and it is
    a fact, not a preference (evidence under OBSERVED, and recorded as invariant
    39(a)): at `2026.09.0` the action has no `dockerfile` input, GitHub ignores
    unknown `with:` keys silently, and the fallback is `${context}/Dockerfile` =
    `./Dockerfile`, which does not exist here. The literal contract would build a
    nonexistent Dockerfile — a red run at best, an image built from the wrong
    file at worst. The intent's F8 sentence ("exposes `context` and `dockerfile`
    inputs") is the stale side; `.ai-dlc/` is human-owned (AGENTS.md), so the
    spec text is left untouched and the mismatch is carried here plus in the
    shape test, which goes **red if someone restores the spec's spelling** (the
    assertion pins `file` == `app/Dockerfile` AND `dockerfile` absent; both
    mutations were demonstrated). One line in the intent, for the maintainer.
  - **`prepare` does NOT run the matrix action; it runs exactly once, in
    `prepare-matrix`.** (Corrected after review: an earlier draft of this entry
    and the PR body claimed `prepare` ran it too and "the action runs twice".
    That was wrong — on this head `prepare` has four steps (checkout,
    helpers/info, version guard, normalize), exports no `build_matrix`, and
    `grep -c prepare-multi-arch-matrix build-image.yaml` returns `1`. The claim
    described an intent that was never in the diff.) Reading the frozen contract
    directly: its `prepare` bullet (`.ai-dlc/…/unit-03-…md:28-33`) lists only
    `actions/checkout`, `helpers/info` with `path: "./app"`, the six outputs, and
    the `image_name`/`registry_prefix` derivations — **no** matrix step. The
    `prepare-multi-arch-matrix` action appears solely under the separate `Job
    prepare-matrix` bullet (`:34-36`), and `build` reads its matrix from there.
    (apps-example has no `prepare-matrix` job at all — its `build` reads
    `needs.prepare.outputs.build_matrix`; this repo's contract deliberately split
    the action into its own job.) Single-use is therefore contract-correct, and
    the reviewer's suggested "add the step to `prepare`" would have added a step
    the contract does not ask for and re-introduced the apps-example topology the
    contract moved away from. No code change; the false statement is corrected
    here and in the PR body.
  - **Assertions beyond the frozen list.** The contract enumerates: triggers, the
    guard on every job, the pinned refs, `context` + Dockerfile, the three
    permissions, the guard's existence, and the tag list. I added, each with a
    failure mode it closes: `nothing beyond those three` per GHCR job and
    `no packages/id-token grant` on the two jobs that never touch the registry
    (least privilege is only pinned if widening it goes red);
    `no secret other than GITHUB_TOKEN` (D2's "no PAT" is otherwise unpinned);
    `guard exits non-zero on a mismatch` — the first harness run showed a guard
    that prints `::error::` and then `exit 0` passes an existence-only check
    while still pushing the mismatched tag;
    `guard runs before the outputs are produced/consumed`;
    `declares every job whose outputs it reads` for `build` and `manifest`
    (GitHub only resolves `needs.<job>.outputs.` for declared needs — dropping
    `prepare` from `build`'s needs would push a versionless `:latest`, and the
    harness proved this catches it); the four io.hass labels individually;
    `push: true`; `persist-credentials: false`; `runs-on: matrix.os`;
    `fail-fast: false`; `manifest needs build`; and the parser self-check block.
    Everything the contract asks for is still asserted first and separately; the
    additions are additive, so the contract's own reading of the file cannot be
    weakened by them.
  - **The guard strips helpers/info's JSON quotes.** The contract says "fails
    unless the tag (minus `v`) equals `app/config.yaml`'s `version` as reported
    by helpers/info". Read literally that comparison never succeeds, because the
    action reports `"1.0.0"`. The comparison is against the reported value with
    the surrounding quotes removed — verified behaviour, not a guess (OBSERVED).
  - **`prepare` exports one extra output (`image`)** beyond the contract's list,
    so the registry path the run pushes to is visible in the job's outputs
    (`image_name`/`registry_prefix` alone hide a typo'd `image:`). Cheap,
    additive, and used by nothing.
  - **`actions/checkout@v4`, not apps-example's `@v7.0.1`.** This repo pins
    checkout to v4 in both existing workflows; matching the repo is the smaller,
    consistent choice, and the contract pins only the three HA actions.
  - **`push: true` is authored as a YAML boolean.** The contract says `push:
    true`; the builder compares `inputs.push == 'true'`, which GitHub evaluates
    against the input's *string* form, and its default is the string `"false"`,
    so `true` and `"true"` behave identically. Left as the contract's literal
    `true`, and the shape test accepts either spelling.
  - `manifest`'s `if:` carries the event-name conjunction on top of the
    repository guard (see NOT VERIFIED). apps-example gates this same job on its
    `publish` input; with no `workflow_call` input here, naming the two real
    triggers is the equivalent. The contract's words were "needs build;
    tag/dispatch-publish", which this reads directly.
  - Runner OS: `ubuntu-24.04` for the two non-matrix jobs, and `matrix.os` for
    `build`. The contract is silent; ci.yaml and factory-gate.yaml both pin
    `ubuntu-24.04` (with a comment that `ubuntu-latest` migrates base images
    2026-10-19), and the matrix supplies `ubuntu-24.04`/`ubuntu-24.04-arm`.
  - The workflow carries a long WHY header and inline comments. The contract
    specifies keys, not prose; this repo's convention for a security- or
    pipeline-critical file (`ci.yaml`, `factory-gate.yaml`) is to explain the
    guards in place. Deletable without touching behaviour.
  - No invariant existed for the image pipeline, so I appended **invariant 39**
    (index row + a `## Build & distribution` section) — the issue-to-PR skill
    names this as a deliverable ("append only what the unit genuinely
    established … and say so in the PR body"). Flagging for the reviewer:
    AGENTS.md's factory section also lists `invariants.md` as a human-owned
    document, so if that reads as exclusive, dropping the section is the whole
    revert and nothing else in this PR depends on it.

GATES
  Code head is the commit adding `build-image.yaml`, `scripts/test_build_workflow.py`,
  the one `CI / gates` step + header line in `ci.yaml`, the docstring edit in
  `test_app_packaging.py`, invariant 39, and this report. No backend or frontend
  application code changed.
  `cd backend && uv run pytest -q`:
    1761 passed, 1 warning in 200.43s (0:03:20) — exit 0
    (the warning is the pre-existing `fastapi/testclient.py` Starlette
    deprecation notice, present at `develop` too; the count equals the `develop`
    baseline because this unit adds no pytest test — the shape test is a
    standalone stdlib script, per the frozen contract)
  `uv run pytest -q tests/test_app_packaging.py`:
    14 passed, 1 warning in 0.06s — the same 14 as `develop`, module modified
    only in its docstring
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    136 files already formatted
    (136 = the count at `develop`; no new pytest module was added)
  `python3 scripts/test_build_workflow.py` (standalone, same pass):
    ALL PASS — exit 0, 88 named checks
  `python3 scripts/test_factory_gate.py` (the neighbouring gates step):
    ALL PASS
  `python3 scripts/check_contract_consistency.py --unit
  .ai-dlc/app-distribution/unit-03-ghcr-image-pipeline.md`:
    `PASS: 5 contract-consistency finding(s) across 64 spec documents` — five
    pre-existing WARNs in other documents (the `image_name` WARN U01/U02 listed no
    longer fires: the checker excludes `reports/`, so those earlier mentions no
    longer corroborate it; the name is still right on the builder's own
    `action.yml` + apps-example). Advisory; none names this unit.
  `git diff -U0 .github/workflows/ci.yaml | grep -c '^-[^-]'` → `0` (additions
  only); `git diff --stat` → `ci.yaml | 17 +`, `test_app_packaging.py | 15 +-`,
  `invariants.md | 36 +`, plus two new files.
  Frontend quartet: not applicable — no SPA surface, API shape, Ingress
  middleware, or static serving changed. The unit's Discipline is backend and its
  Scope names two new files, one CI step and one docstring.

UNKNOWN — behaviour you could not explain
  - none. The things I could not check from here (a real Actions run, a GHCR
    login, an anonymous pull) are in NOT VERIFIED rather than guessed at.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "Every job carries `if: github.repository == 'jptrsn/sonduit'`" is read
    literally: the string `if: github.repository == 'jptrsn/sonduit'` appears in
    each of the four job blocks. `manifest` additionally conjoins the event-name
    test, which keeps that substring intact.
  - "outputs `image`/`version`/`architectures`/`name`/`description`/`url` as in
    apps-example" → each is exported as a job output from the step that produces
    it (`architectures` straight from `steps.info`, the rest from `normalize`,
    which is where apps-example reads them, including the conditional `url`).
  - "`image-tags:` = config version + `latest`" → a two-line block scalar, first
    the version then `latest`, matching apps-example byte-for-byte in shape; the
    builder makes the first tag the primary one the manifest looks up, so order
    matters and is pinned exactly (an out-order or extra tag goes red).
  - "the version-guard step exists (in `prepare`, before use)" → one step whose
    name names the guard, positioned after `helpers/info` and before `normalize`
    and the matrix step, reading `steps.info.outputs.version`.
  - The guard's readable message: `::error::` (so Actions surfaces it) plus the
    file name and the key to bump, per the contract's "fail with a readable
    message".
  - "stdlib-only, same discipline as `scripts/test_factory_gate.py`" → line-based
    text parsing, `re`/`sys`/`pathlib` only, `print` + a failure list +
    `sys.exit(1)`, and assertions on `run:` shell bodies as well as keys — the
    reason the guard's `exit 1` and the two shell expansions are assertable at all.
  - `python3 scripts/test_build_workflow.py` from `working-directory: .` resolves
    its own path from `__file__`, so the step's working directory is a contract
    detail rather than a functional need; pinned anyway because the contract
    pins it.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (ingress allowlist): untouched; nothing in this unit touches the app.
  - B2 (full-track stream URLs need the MA queue flow): open, upstream,
    untouched; its tripwire tests were not modified and stay green in the full
    suite above. B3: untouched.
  - No new blockers; no `needs-human`. Nothing in the frozen contract was
    unimplementable: `build-image.yaml` did not exist, `scripts/` had no
    build-workflow shape test, `CI / gates` had no such step, and
    `test_app_packaging.py` still carried the retired premise — all four
    re-verified at `c17266f` before starting. `Depends on: #74` is CLOSED
    completed (`repository.yaml` landed as `c17266f`).
  - FINDINGS (not fixed, adjacent, reported per AGENTS.md "stay in scope"):
    1. `.ai-dlc/app-distribution/intent.md` F8 says the `build-image` action
       "exposes `context` and `dockerfile` inputs"; at `2026.09.0` the second is
       named `file`. One sentence, human-owned file — the fix belongs in the
       spec, and invariant 39(a) + this report carry it meanwhile.
    2. (Corrected) The frozen contract places the matrix action ONLY in
       `prepare-matrix`; `prepare` has no matrix step, and the workflow uses the
       action exactly once (see DEVIATIONS). There is no double-run and nothing
       for the maintainer to delete. The earlier draft of this entry that said
       otherwise was wrong and is fixed here.
    3. `app/config.yaml` has no `url` key, so the pushed image carries no
       `io.hass.url` label (the conditional mirrors apps-example). Adding `url`
       to the manifest is a one-line, human-side choice that would light up the
       store listing's homepage on the image labels too; not this unit's scope.
    4. `scripts/` now has four stdlib shape tests but no runner that runs them
       together; `CI / gates` names each one as its own step. A `scripts/`
       aggregator would keep new ones from being forgotten — out of scope here,
       and this unit adds to the existing per-step pattern rather than
       inventing one.

## Invariants

Appended **invariant 39** (index row + a new `## Build & distribution` section):
the published image comes only from `build-image.yaml`, its Dockerfile input is
spelled `file:`, `app/config.yaml` `version` is the single source of truth for
the tag, GHCR auth is `secrets.GITHUB_TOKEN` alone with the two registry jobs
holding exactly the three permissions, and every job keeps the fork guard — each
with its WHY. A future session must not undo any of the four, and three of them
are invisible to a reviewer reading the YAML alone. Flagged in DEVIATIONS
because AGENTS.md also lists `invariants.md` as human-owned.
