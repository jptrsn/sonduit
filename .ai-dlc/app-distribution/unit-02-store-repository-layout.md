---
status: completed
workflow: default
depends_on: [unit-01-configuration-ui-parity]
discipline: backend
---

# Unit 02: Store Repository Layout — repository.yaml + Install Docs

The repository has no `repository.yaml`, so the Supervisor will not load it
as an app repository at all (intent F7). This unit makes the repo
installable-as-a-source: the manifest file, the install documentation, and
a pin so the manifest cannot rot. The `app/` folder stays exactly where it
is (decision D1 — the Supervisor finds apps at any depth; moving it churns
`test_app_packaging.py`'s frozen path constants for nothing).

## Frozen contract

- New `repository.yaml` at the repository root, exactly these keys
  (intent F7; `name` is the only required key, all three are set):
  - `name: "Sonduit"`
  - `url: "https://github.com/jptrsn/sonduit"`
  - `maintainer: "jptrsn <jptrsn@users.noreply.github.com>"`
  The `url` and `maintainer` values are the D-approved defaults (the
  GitHub noreply address keeps the maintainer contact real without a
  personal address). A changed `url` changes the Supervisor's repository
  ID — it must match the actual clone URL users add.
- New pinning test in `backend/tests/test_app_packaging.py`:
  `test_repository_yaml_present_and_valid` — file exists at the repo root;
  the three keys are present and non-empty, parsed with the same
  dependency-free regex style already used for `config.yaml` (no new
  dependency, repo rule). Assert `slug: sonduit` and `name:` in
  `app/config.yaml` are unchanged (the folder is NOT moved — D1; the pin
  documents that the app folder is `app/`, not the slug).
- `README.md` gains an **Install on Home Assistant** section: the My-
  Home-Assistant badge link pre-filling the add-repository dialog
  (`https://my.home-assistant.io/redirect/supervisor_add_addon_repository/
  ?repository_url=https%3A%2F%2Fgithub.com%2Fjptrsn%2Fsonduit` — intent F7
  "Make it one step"), the three-step add/install flow, and a pointer to
  `docs/install-ha.md` (U06) for the option values. Compose/dev usage
  stays as documented today.
- `app/long_description.md` gains the same repository URL (users read it in
  the app store page).

## Scope

`repository.yaml` (new), `backend/tests/test_app_packaging.py`,
`README.md`, `app/long_description.md`. Nothing else — specifically NOT
`app/config.yaml`, NOT `app/Dockerfile`, NOT the `.github/` tree (U03).

## Build steps

1. Failing pin test first.
2. Author `repository.yaml`.
3. README + long_description install sections.
4. Backend trio.

## Completion Criteria

- [ ] `repository.yaml` exists at the root with `name`, `url`, `maintainer`
      non-empty; `url` matches the canonical GitHub clone URL.
- [ ] New pin test asserts the manifest keys and that `app/config.yaml`'s
      `slug`/`name` are unchanged; it fails red when a key is removed
      (show red-on-removal in the PR description per the negative-test
      harness rule).
- [ ] README carries the My-Home-Assistant add-repository badge/link and a
      short install flow; long_description carries the repository URL.
- [ ] `git diff` shows no change under `app/` and no change to existing
      `test_app_packaging.py` pins.
- [ ] Backend trio green.
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human): adding the repository URL in a real HA instance
  shows a "Sonduit" section (requires U03's image to actually install;
  tracked in the distribution-duties issue).
