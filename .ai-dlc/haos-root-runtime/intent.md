---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-12-09
status: approved
quality_gates:
  - name: backend-tests
    command: "cd backend && uv run pytest -q"
  - name: backend-lint
    command: "cd backend && uv run ruff check ."
  - name: backend-format
    command: "cd backend && uv run ruff format --check ."
---

# HAOS Root Runtime: v1.0.0 Startup Fix, Options Observability, 1.0.1

## Problem

Field report #86 (2026-12-09, operator's HAOS): **v1.0.0 cannot start on any
HAOS/Supervised install.** The image ships a uid-1000 runtime
(`app/Dockerfile:39-42`: `useradd sonduit`, `chown sonduit:sonduit /data`,
`USER sonduit`), and the Supervisor's file model assumes a root container
(F1/F2 below), producing two stacked failures:

1. **The crash** — the Supervisor bind-mounts a root-created host directory
   over the image's `/data` with no chown anywhere in the mount path (F1),
   so `Database.open()`'s `mkdir` succeeds silently (the dir exists) and
   `sqlite3.connect` fails with EACCES creating the file. App state:
   `error`, traceback `sqlite3.OperationalError: unable to open database file`.
2. **The silent misconfiguration** — the Supervisor writes
   `/data/options.json` root-owned `0600` (F2); a uid-1000 process cannot
   read it; `app/ha_options.py:54-57` catches `OSError` and no-ops by design,
   so the options bridge (invariant 20) applies **nothing** — the app runs on
   image ENV defaults no matter what the operator configured in the UI, with
   no log line saying so. An install where only failure 1 were worked around
   would still ignore `MA_BASE_URL` and every other option, and there is no
   operator-side workaround: the only door that could point the app elsewhere
   is `options.json` itself.

Why the repo's verification could not catch this (F4): `docker-compose.yml`
mounts a **named volume** (`sonduit-data:/data`), which Docker initializes
from the image's directory — inheriting the `sonduit:sonduit` ownership the
Dockerfile set — while the Supervisor uses a **host bind mount** of a
root-created directory. The mount semantics differ; the 2026-10-13 container
verification (which found the uv EACCES restart loop) ran under compose.

**Owner decisions (2026-12-09, recorded in the #86 comment):** fix fork
**(a) — run the container as root**; delivery route **elaborated unit via the
factory** (#86 is the field report, a new unit issue carries the work, no
hotfix branch, no blockers.md entry); release **1.0.1** (version bump + new
tag; the MVP trial on #79 resumes against 1.0.1); the unreadable-options case
becomes **observable** (one WARNING). This intent elaborates those decisions
into a spec chain.

Scope notes carried from #86: the media map (`/media`) is unaffected (read-only
use works under a root-owned `o+rx` directory); the DB path logic (invariant
15) and the options-bridge parsing (invariant 20) are correct as written — the
defect is the runtime user vs the Supervisor's file ownership.

## Decisions (D — settled by human-approved elaboration, 2026-12-09)

- **D1 — The image runs as root (fork (a), owner-approved 2026-12-09).**
  Drop `USER sonduit` and the `useradd`/`chown` lines; keep `mkdir -p /data`
  (the image's own contract that `/data` exists for compose/dev, and
  `SONDUIT_DATA_DIR=/data`'s target). Both failures disappear: a root runtime
  can write the Supervisor's root-created `/data` and read its root-owned
  `0600` options file. This matches the HA add-on convention (F3); AppArmor
  (`protected: true`, default profile) still applies and is untouched.
  **Rejected (b)** — keep uid 1000 with a root startup phase (chown, read
  options, `setgid`/`setuid`, `execv`): preserves uid isolation but adds a
  privilege-drop mechanism the entrypoint must keep correct across every
  restart shape, for a posture the add-on platform does not provide anyway
  (F3); **rejected (c)** — s6-overlay/HA base-image pattern: heavier
  supervision stack, the field report itself records it as probably not
  warranted.
- **D2 — A present-but-unreadable options file logs exactly one WARNING; an
  absent file stays silent (owner-approved, #86 Q4).** `apply_options_file`
  splits its `OSError` arm: `FileNotFoundError` (dev host — expected, pinned
  silent by the existing test) returns `{}` without logging; any other
  `OSError` — and `UnicodeDecodeError`, the same present-but-unusable class —
  logs one WARNING naming the path and returns `{}`. The WARNING carries no
  option values or secret material (the names-only logging precedent in
  `ha_options.main`). Failure 2 was silent *by design* ("a broken options
  file never blocks app start" — invariant 20, unchanged); the design stands,
  the silence does not: an install that cannot read its options must say so.
- **D3 — The 1.0.1 version bump rides the unit.** `app/config.yaml`
  `version: "1.0.1"` and the `app/Dockerfile` `ARG BUILD_VERSION` default move
  **together** — `test_dockerfile_version_label_matches_config_version`
  requires them equal, and the fix PR is already editing that Dockerfile, so
  splitting the bump out would manufacture a conflict. The release cut
  (`release/v1.0.1` from `develop` → `main`, tag `v1.0.1` on the main merge
  commit, builder re-publish, #79 trial resume) stays human gitflow work per
  the 2026-12-04 ruling; the `v1.0.0` tag keeps pointing at the broken image
  — a tag identifies content.
- **D4 — The invariant 20 amendment rides the unit PR verbatim (U05
  pattern).** Invariant 20's uid-1000/`--no-sync` rationale is amended, not
  replaced: the root-runtime fact, the reframed `--no-sync` WHY (as root, uv's
  freshness-check re-sync would *succeed* and mutate the baked venv on every
  start; the 2026-10-13 EACCES restart loop becomes the historical arm), and
  the D2 observability split. The verbatim text lives in the unit spec; the
  reviewer checks the PR against it; a reviewer who finds the fork re-opened
  raises `needs-human`, not a rewrite. The invariant index row for 20 stays
  true unamended (it never named the runtime user).

## Verified external facts

Carried from #86 (supervisor@main, read 2026-12-09; the `chmod(0o600)`
citation re-verified at draft time by direct fetch of
`supervisor/utils/json.py`, 2026-12-09):

- **F1** — The Supervisor creates the host-side data directory as root and
  never chowns it into the container: `supervisor/apps/app.py:1207`
  (`setup_data` → `self.path_data.mkdir()`), no `chown` in the mount path
  (a code search hits only `.devcontainer/`), and bind-mounts it over
  `/data`: `supervisor/docker/app.py:467-476`
  (`DockerMount(BIND, path_extern_data → /data, read_only=False)`). A
  non-root runtime therefore gets EACCES at
  `backend/app/db/database.py:99` (`sqlite3.connect`) — the `mkdir(parents=True,
  exist_ok=True)` at `:98` succeeds silently because the directory exists.
- **F2** — The Supervisor writes the app's options through `write_json_file`,
  which ends with `jsonfile.chmod(0o600)`, owner root
  (`supervisor/utils/json.py:65`). A uid-1000 process cannot read the file;
  `app/ha_options.py:54-57` catches `OSError` → `{}` with no log line, so
  every UI-configured option is silently dropped (invariant 20 applies
  nothing).
- **F3** — The HA add-on convention is a root runtime: the add-on base image
  and the official tutorial drop no privileges (the reason neither failure
  surfaced upstream), and AppArmor (`protected: true`, default profile)
  constrains a root container the same way it would a non-root one.
- **F4** — Compose verification could not see this: a Docker **named volume**
  is initialized from the image's directory contents and inherits their
  ownership (`sonduit:sonduit` → writable), while the Supervisor's **host
  bind mount** shadows the image directory with a root-created host directory.
  The 2026-10-13 container verification ran under compose and found the uv
  EACCES loop (invariant 20's `--no-sync` history), not the ownership clash.

## Non-goals

- s6-overlay / supervision stacks, AppArmor profile work, media-map changes
  (`/media` read-only use is unaffected — #86 scope note).
- Any change to `database.py`'s path logic (invariant 15 is correct as
  written — #86) or to the options-bridge parsing semantics (only the silent
  arm becomes observable — D2).
- The release cut, tag, ghcr re-publish, and the #79 MVP-trial re-run (human
  gitflow duties; D3).
- Any new dependency (backend or frontend).
