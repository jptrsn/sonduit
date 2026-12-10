---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: Root Runtime — HAOS Startup Fix, Options WARNING, 1.0.1

Field report #86: v1.0.0 cannot start on any HAOS/Supervised install — the
uid-1000 runtime collides with the Supervisor's root-created `/data` bind
mount (the crash) and its root-owned `0600` `options.json` (the silent
option-drop). Owner decisions 2026-12-09 (#86 comment): fork **(a)** root
runtime, factory-unit delivery, **1.0.1** release, WARNING on
present-but-unreadable options. This unit carries all four; the release cut
and the #79 trial re-run stay human.

**Human-approved spec fork (2026-12-09, intent D1/D2/D4, recorded in the #86
comment):** the image runs as root; invariant 20's uid-1000/`--no-sync`
rationale is amended and the unreadable-options arm becomes observable. This
unit's PR carries the invariant-20 amendment verbatim (below); the reviewer
checks it against this spec. If the reviewer finds the fork re-opened, that
is a `needs-human`, not a rewrite.

## Frozen contract

- **Invariant 20 amendment (`.agent/invariants.md`; the PR must contain
  exactly this body, wording).** The index row for 20 is unchanged (it never
  named the runtime user); no other invariant changes. The body becomes:

  > **20. HA app options are consumed by the app itself.** The image CMD runs
  > the entrypoint `app/ha_options.py` (`uv run --frozen --no-sync python -m
  > app.ha_options`): it reads `/data/options.json` — the file the Supervisor
  > writes the configured options to — and applies every non-blank string
  > option to the environment under its own name, then `execv`s uvicorn in
  > the exact form the image was verified with (unit 01 report:
  > `uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8099`).
  > The image runs as **root** (haos-root-runtime D1, 2026-12-09): the
  > Supervisor creates the host-side `/data` directory as root with no chown
  > anywhere in the mount path and bind-mounts it over the image's `/data`
  > (#86, supervisor@main 2026-12-09), and writes `options.json` root-owned
  > `0600` — so a non-root runtime can neither create the database nor read
  > the options at all. v1.0.0 shipped a uid-1000 runtime and could not start
  > on any HAOS/Supervised install (#86: failure 1, the crash; failure 2,
  > the silently ignored options). `--no-sync` is load-bearing, not
  > belt-and-braces: the venv is baked by a root-owned `RUN uv sync` layer
  > that runs *before* `COPY backend/`, so uv's editable-install freshness
  > check sees a stale project at runtime — under the old uid-1000 runtime
  > that re-sync died with EACCES on the root-owned `.venv` (a container
  > restart loop observed in container verification 2026-10-13), and under
  > the root runtime it would *succeed* and mutate the baked venv on every
  > start. Either way the runtime environment must stay immutable by design;
  > `--no-sync` says exactly that (`--no-dev` does not fix it; the re-trigger
  > is the project freshness check, not the dev extras). The pinning test
  > asserts the exact CMD form. The Supervisor does **not** inject app
  > options into the container's environment; the HA developer docs describe
  > the app's own script parsing `/data/options.json`
  > (developers.home-assistant.io/docs/apps/configuration, "App script";
  > tutorial "Bonus: Working with app options"). A missing file (dev host)
  > leaves the environment untouched **and silent**; a file that exists but
  > cannot be read or decoded leaves the environment untouched and logs
  > **one WARNING** (haos-root-runtime D2 — #86's failure-2 was silent by
  > design, which is why an install could ignore every UI option with no log
  > line); an empty/blank/non-string value or a malformed file leaves the
  > environment untouched. The plain env-var configuration (invariants
  > 15/18) stays the fallback, and a broken options file never blocks app
  > start (unit 03 criterion 6 shape). WHY: unit 04's "HA app options"
  > deliverable (Settings → Apps → Sonduit) was dead configuration without a
  > consumer — the first round-1 review finding F1 (major, fact). The
  > entrypoint indirection looks removable ("just run uvicorn"); it is not —
  > reverting the CMD to bare uvicorn silently drops the options consumer
  > (the pinning tests in `tests/test_app_packaging.py` exist to make that
  > loud).

- **`app/Dockerfile` (the only runtime-user change):**
  - Replace the `RUN useradd --uid 1000 --create-home sonduit && mkdir -p
    /data && chown sonduit:sonduit /data` + `USER sonduit` block with
    `RUN mkdir -p /data` — no `USER` directive anywhere in the file (D1:
    root runtime; the image's `/data` stays for compose/dev and
    `SONDUIT_DATA_DIR=/data`).
  - `ARG BUILD_VERSION=1.0.0` → `ARG BUILD_VERSION=1.0.1` (D3;
    `test_dockerfile_version_label_matches_config_version` requires the
    default to equal `app/config.yaml`'s `version`).
  - Rewrite the CMD comment block (the "runs as the sonduit user" claim and
    the uid-1000 EACCES framing): root runtime per invariant 20 / D1, and
    `--no-sync`'s WHY reframed — as root the freshness-check re-sync would
    *succeed* and mutate the baked venv on every start; the 2026-10-13
    EACCES restart loop is the historical arm of the same immutability
    requirement.
  - **Byte-identical:** the `CMD` list (the pinning test asserts it), the
    `LABEL` block, `ENV`, the uv/venv layer order, both `COPY` stages,
    `EXPOSE`, `HEALTHCHECK`.

- **`app/config.yaml`:** `version: "1.0.0"` → `version: "1.0.1"`. Nothing
  else in the file (options/schema/map/labels untouched).

- **`backend/app/ha_options.py` (D2 — the observable arm):** split the
  current single `except (OSError, UnicodeDecodeError): return {}` into
  `except FileNotFoundError: return {}` (silent — dev host, pinned by the
  existing test) ahead of `except (OSError, UnicodeDecodeError) as exc:`
  which logs **one** WARNING from the `app.ha_options` logger naming the
  path and the exception, then returns `{}`. The message carries no option
  values or secret material (the names-only precedent in `main`). The module
  docstring's degradation paragraph gains the present-but-unreadable arm.
  `main()`, `UVICORN_ARGS`, and the value-filtering logic are unchanged.

- **`backend/tests/test_app_packaging.py`:**
  - Update the stale `--no-sync` comment inside
    `test_dockerfile_cmd_runs_the_options_bridge_entrypoint` ("without it the
    non-root runtime hits EACCES…") to the root-runtime framing (as root the
    re-sync would succeed and mutate the baked venv; invariant 20 / D1).
  - New pin `test_dockerfile_runs_as_root`: the Dockerfile contains no
    `USER` directive — a non-root runtime reintroduces #86's failures unless
    invariant 20 is amended with a working mechanism (D1). The exact
    assertion shape is the build's; the requirement is that re-adding
    `USER sonduit` (or any non-root user) fails the suite.
  - Existing pins untouched and green unchanged — in particular the exact
    CMD list and `UVICORN_ARGS` tuple.

- **`backend/tests/test_ha_options.py`:**
  - New `test_present_but_unreadable_options_file_logs_one_warning`: a
    deterministic present-but-unreadable probe — pass a **directory** path
    (`tmp_path` itself; `read_text` raises `IsADirectoryError ⊂ OSError`,
    user-independent, works under root or not) — and assert `applied == {}`,
    `environ` untouched, and exactly one WARNING record from `app.ha_options`
    naming the path (caplog).
  - New `test_missing_options_file_stays_silent`: the absent-file case logs
    no WARNING at or above WARNING from `app.ha_options` (the dev-host
    no-op stays quiet; complements the existing
    `test_missing_options_file_leaves_environment_untouched`, which stays
    green unmodified).
  - All existing tests green unmodified (missing/empty/blank/non-string/
    malformed/non-object arms).

## Scope

`app/Dockerfile`, `app/config.yaml`, `backend/app/ha_options.py`,
`backend/tests/test_app_packaging.py`, `backend/tests/test_ha_options.py`,
`.agent/invariants.md` (the invariant-20 body amendment verbatim, above —
nothing else in the file). No other backend app code, no frontend, no
workflows, no new dependencies.

## Build steps

1. Red: add `test_dockerfile_runs_as_root` and the two `test_ha_options.py`
   tests; run the backend trio — the pin fails (a `USER` directive exists)
   and both new ha_options tests fail (the read arm is silent).
2. `app/Dockerfile`: swap the useradd/chown/USER block for `RUN mkdir -p
   /data`; bump `ARG BUILD_VERSION` to `1.0.1`; rewrite the CMD comment
   block.
3. `app/config.yaml`: `version: "1.0.1"`.
4. `backend/app/ha_options.py`: the `FileNotFoundError` split + WARNING arm
   + docstring paragraph.
5. `.agent/invariants.md`: the invariant-20 body amendment verbatim; the
   stale comment in `test_app_packaging.py`.
6. Green: backend trio; quote the negative demos in the PR description
   (re-add `USER sonduit` → pin red; restore the silent arm → warning tests
   red).

## Completion Criteria

- [ ] Dockerfile: no `USER` directive; `RUN mkdir -p /data` present;
      `ARG BUILD_VERSION=1.0.1`; the `CMD` list and every other frozen
      element byte-identical (pins green).
- [ ] `app/config.yaml` `version: "1.0.1"`; the version-label pin green
      (config version == ARG default == label).
- [ ] `ha_options.py`: absent → `{}` silently; present-but-unreadable /
      undecodable → `{}` plus exactly one `app.ha_options` WARNING naming
      the path, no value or secret material in the message.
- [ ] New tests green; `test_dockerfile_runs_as_root` demonstrated red on
      re-adding `USER sonduit`, and the warning tests red on restoring the
      silent arm (negative demos quoted in the PR description).
- [ ] All pre-existing `test_ha_options.py` and `test_app_packaging.py`
      tests green unmodified (except the comment update and the two new
      tests).
- [ ] Invariant 20's body matches this spec verbatim; the index row and all
      other invariants unchanged (`git diff` quoted in the report).
- [ ] Backend trio green.
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human, container/device policy): `docker build` +
      `docker compose up` under the root runtime reach startup + health
      (a compose check cannot see the Supervisor's file model — #86's F4 —
      and is listed here because the Dockerfile changed, not because it
      gates the PR); the HAOS 1.0.1 trial (install reaches "Application
      startup complete", UI-configured options reach the process) is #79's
      checklist, executed after the human cuts `release/v1.0.1` and tags.
