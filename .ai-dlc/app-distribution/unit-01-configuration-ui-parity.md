---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: Configuration UI Parity — MA_STREAM_BASE_URL Option + Env-Read Pin

Every environment variable the backend reads must be settable through the
Home Assistant app configuration UI, or be a pinned dev-only variable.
Today `MA_STREAM_BASE_URL` (read by `app/ma/config.py`) is env-only: the
Supervisor writes options to `/data/options.json` and the bridge
(`app/ha_options.py`) exports them under their own names, so the fix is one
`options` + `schema` pair — but the class of drift is what gets pinned
(intent D6). This unit is the prerequisite for the install runbook (U06):
an operator must be able to point stream redirects at a LAN-reachable
address without shell access.

## Frozen contract

- `app/config.yaml` gains, in `options:` and `schema:` (both, exact keys —
  the bridge exports under the option's own name, `app/ha_options.py`
  docstring):
  - `MA_STREAM_BASE_URL` with default `""` (quoted `""` in YAML, same style
    as the existing `MA_ACCESS_TOKEN` empty-string default) and schema
    `str`. WHY comment above the option key (repo convention, pinned by
    `test_ha_bridge_options_carry_why_comments`'s `_why_comment_above`
    helper — follow it; empty default because `app/ma/config.py` derives
    `port + 2` from `MA_BASE_URL` when unset).
  - The existing pins that must stay green untouched:
    `test_every_option_has_a_schema_entry`,
    `test_ha_bridge_options_have_exact_defaults` (the two
    `SONDUIT_HA_PLAYLIST_MIRROR`/`SONDUIT_HA_PLAYBACK_EVENTS` entries),
    `test_ha_bridge_options_carry_why_comments`, and the unit-05
    invariant-20 options/schema block of `test_app_packaging.py` — adding a
    key does not alter them; a rewrite of them is a needs-human.
- New pinning test in `backend/tests/test_app_packaging.py`
  (`test_every_env_var_the_backend_reads_is_a_ui_option_or_dev_only`):
  - Statically scan `backend/app/**/*.py` for
    `os.environ.get(<NAME>` / `environ.get(<NAME>` string literals (the
    codebase's only env-read forms — established by grep at elaboration;
    the few `environ`-passing helpers like `app/ha_options.apply_options_file`
    take a dict argument and are not env reads).
  - Allowed set = `options:` block keys of `app/config.yaml` ∪ dev-only
    allowlist (intent D6): `HA_WS_URL`, `HA_BASE_URL`, `HA_ACCESS_TOKEN`,
    `SUPERVISOR_TOKEN`, `SONDUIT_STATIC_DIR`.
  - Assert no read name falls outside the allowed set. The test is
    self-updating against the `options:` block, so U05's options changes
    need no test edit.
- `app/long_description.md` options table gains the `MA_STREAM_BASE_URL`
  row (what it does: overrides the derived MA stream-server base used for
  Subsonic stream/redirect URLs; leave empty for the `MA_BASE_URL` port+2
  default) and a short "Dev-only variables" paragraph naming the five
  allowlisted variables and why they are not UI options (Supervisor-injected
  or dev-host only — intent D6 WHY).

## Scope

`app/config.yaml`, `backend/tests/test_app_packaging.py`,
`app/long_description.md`, README options table (keep it in lockstep with
the long_description table — README already documents options).
No backend code changes: `app/ma/config.py` already reads the name;
`app/ha_options.py` needs nothing (name passthrough).

## Build steps

1. Write the failing pin test first (red before the option exists),
   following the dependency-free block parsers already in
   `test_app_packaging.py` (`_block_keys`, `_block_entries`).
2. Add `MA_STREAM_BASE_URL` to `options:` and `schema:` with its WHY
   comment, matching the file's comment style.
3. Docs rows in `app/long_description.md` + README.
4. Run the backend trio; confirm the two existing option/schema pins and the
   unit-05 frozen block are byte-identical (`git diff` on those hunks must
   be empty).

## Completion Criteria

- [ ] `app/config.yaml` has `MA_STREAM_BASE_URL` in both `options:` (default
      `""`) and `schema:` (`str`) with a WHY comment above the option key.
- [ ] New test pins every `os.environ` read name in `backend/app/` to
      options ∪ the five-variable dev-only allowlist; it fails if an
      unlisted name is added (demonstrate red-on-addition in the PR
      description per the negative-test harness rule: show it failing for a
      deliberately added fake name, then remove).
- [ ] `test_app_packaging.py` existing option/schema pins
      (`test_every_option_has_a_schema_entry`, exact-default, str-schema,
      why-comment tests) pass unchanged.
- [ ] `app/long_description.md` and README document `MA_STREAM_BASE_URL` and
      the dev-only variables with their WHY.
- [ ] Backend trio green: `cd backend && uv run pytest -q`,
      `uv run ruff check .`, `uv run ruff format --check .`.
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human): the Supervisor UI renders the new option (requires
  the installed app — U02/U03 + human smoke).
