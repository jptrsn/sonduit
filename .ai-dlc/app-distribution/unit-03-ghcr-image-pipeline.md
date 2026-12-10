---
status: completed
workflow: default
depends_on: [unit-02-store-repository-layout]
discipline: backend
---

# Unit 03: ghcr Image Pipeline — builder Actions on Tag Push

`app/config.yaml` names `image: ghcr.io/jptrsn/sonduit`, but no image has
ever been pushed (GitHub Packages 404, verified 2026-12-03) — installs
fail at pull. Decision D2: build it in CI with the official Home Assistant
builder actions (intent F8), on `v*` tags, pushing to GHCR with
`secrets.GITHUB_TOKEN` (the builder documents this path; no PAT is added —
repo dependency discipline). The repo's `test_app_packaging.py` docstring
currently records "The builder does not exist in this repo" as a then-fact;
this unit retires that premise and pins the workflow's shape so the image
cannot silently drift from the manifest.

## Frozen contract

- New `.github/workflows/build-image.yaml` (name `Build image`), modeled
  on `home-assistant/apps-example` `build-app.yaml` (intent F8) with these
  hard requirements:
  - `on: push: tags: ['v*']` and `workflow_dispatch`.
  - Every job carries `if: github.repository == 'jptrsn/sonduit'` (the
    apps-example guard — without it a fork builds/pushes).
  - Job `prepare`: `actions/checkout`, then
    `home-assistant/actions/helpers/info` pinned to commit
    `07f46fd2e19967768b5fd3000f91f857452b767c` (2026.11.0) with
    `path: "./app"`; outputs `image`/`version`/`architectures`/`name`/
    `description`/`url` as in apps-example; derive `image_name`
    (`${image##*/}`) and `registry_prefix` (`${image%/*}`).
  - Job `prepare-matrix`: `home-assistant/builder/actions/
    prepare-multi-arch-matrix@2026.09.0` with `architectures`,
    `image-name`, `registry-prefix`.
  - Job `build` (needs prepare-matrix; `strategy.matrix` from the prepared
    matrix, `fail-fast: false`): `actions/checkout` with
    `persist-credentials: false`, then
    `home-assistant/builder/actions/build-image@2026.09.0` with:
    `arch: ${{ matrix.arch }}`, `context: "."`, `dockerfile: "app/Dockerfile"`
    (the monorepo root context — the Dockerfile COPYs `backend/` and
    `frontend/`; D2/D1 make the root the only workable context),
    `container-registry: ghcr.io`,
    `container-registry-password: ${{ secrets.GITHUB_TOKEN }}`,
    `image: ${{ matrix.image }}`, `image-tags:` = config version +
    `latest`, `labels:` (io.hass.type/name/description/url as apps-example),
    `push: true`, `version:` = the config version.
  - Job `manifest` (needs build; tag/dispatch-publish):
    `home-assistant/builder/actions/publish-multi-arch-manifest@2026.09.0`
    with architectures/image-name/registry-prefix/same tags and
    `container-registry-password: ${{ secrets.GITHUB_TOKEN }}`.
  - Job permissions where GHCR is touched: `contents: read`,
    `packages: write`, `id-token: write`.
  - **Version guard step** (in `prepare`, before use): on a `vX.Y.Z` tag
    push, fail with a readable message unless the tag (minus `v`) equals
    `app/config.yaml`'s `version` as reported by helpers/info; on
    `workflow_dispatch`, build the config version (single source of truth,
    D2).
- New `scripts/test_build_workflow.py` (stdlib-only, same discipline as
  `scripts/test_factory_gate.py`) asserting the frozen shape: triggers,
  the repository guard on every job, pinned action refs (helpers/info SHA,
  builder `2026.09.0`), `context: "."` + `dockerfile: "app/Dockerfile"`,
  the three GHCR permissions, the version-guard step exists, and the tags
  list includes the config version + `latest`. It must fail red on each
  missing element (negative-demo in the PR description).
- Wired into the existing `CI / gates` job as one new step
  (`working-directory: .`, `run: python3 scripts/test_build_workflow.py`)
  beside the factory-gate matrix step — job names unchanged (the
  required-check strings in `ci.yaml`'s header comment; `factory-tests`
  `needs` unchanged).
- `backend/tests/test_app_packaging.py` docstring: replace the "The
  builder does not exist in this repo" premise with the current fact
  (builder exists in `build-image.yaml` on tag push; the Dockerfile labels
  must STILL be present because manual/compose builds remain the supported
  non-builder path and the pins above them are unchanged). The existing
  io.hass label/version pins are untouched.

## Scope

`.github/workflows/build-image.yaml` (new),
`scripts/test_build_workflow.py` (new), `.github/workflows/ci.yaml` (one
step added to `gates`), `backend/tests/test_app_packaging.py` (docstring
only). No backend app code.

## Build steps

1. Write `scripts/test_build_workflow.py` red.
2. Author `build-image.yaml` from apps-example; green the script.
3. Add the ci.yaml step; keep the header comment truthful (add one line
   noting the build workflow exists and what the version guard protects).
4. Docstring edit in test_app_packaging; backend trio (the new script must
   also run standalone in the same pass).

## Completion Criteria

- [ ] `build-image.yaml` matches every element of the frozen contract
      (guards, pins, context/dockerfile, tags, permissions, version guard).
- [ ] `scripts/test_build_workflow.py` passes and each frozen element is
      demonstrated red-on-deletion (PR description lists the deletions
      tried — negative-test harness rule).
- [ ] `CI / gates` runs the new script; `factory-tests` needs-list and all
      existing job names unchanged (`git diff` evidence in the report).
- [ ] `test_app_packaging.py` existing image/label/CMD pins pass
      unchanged; docstring reflects the builder now existing.
- [ ] Backend trio green.
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human, distribution-duties issue): pushing tag `v1.0.0`
  produces `ghcr.io/jptrsn/sonduit:1.0.0` + `latest` for amd64 and
  aarch64; anonymous `docker pull` works after the package is made public
  (F10). The workflow YAML is pinned-and-reviewed, not executed, in the PR.
