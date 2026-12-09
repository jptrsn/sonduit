# Phase report — #86 `haos-root-runtime` (MVP-trial finding + owner fork (a))

UNIT (#86: image runtime user vs the Supervisor's file model): COMPLETE

Issue #86, the field report from the MVP trial (#79), carrying the owner's
2026-12-09 decisions recorded in its comments: fork **(a)** run the container as
root, delivery through the factory, observability = **one** WARNING in
`apply_options_file`'s unreadable-file branch, release 1.0.1 (human duty,
downstream). **No unit spec exists for this issue** — the owner's comment routes
the build through a unit issue emitted from an elaborated spec chain, and no such
issue is open (`gh issue list --state all` carries no `U0N …` issue for #86), so
the issue body's Scope / Non-goals / Acceptance Criteria plus the owner's comment
are the contract this build was held to. Recorded under ASSUMPTIONS rather than
papered over. Discipline: **backend + image packaging**. Four files:
`app/Dockerfile`, `backend/app/ha_options.py`,
`backend/tests/test_app_packaging.py`, `backend/tests/test_ha_options.py`. No
dependency touched, no `.ai-dlc/` or `.agent/invariants.md` edit, no workflow or
CI-credential edit, no `app/config.yaml` version change. Base `develop` @
`d611ca6` — the `v1.0.0` tag the finding was filed against.

GO/NO-GO CHECK
  What it was: the acceptance criteria split into what a tests-only run can
  decide and what needs a container. Decidable here: the Dockerfile carries no
  `USER` / `useradd` / `chown` directive while still creating `/data`; the
  pinned CMD list and `UVICORN_ARGS` tuple stay byte-identical; the backend trio
  is green; `apply_options_file` emits exactly one WARNING for a present but
  unreadable options file naming the path, and none for an absent one. Not
  decidable here (tests-only device policy, 2026-10-12): a Supervised install
  reaching "Application startup complete" and leaving state `error`.
  Did you run it:        YES for the decidable half; NO for the live half.
  What you observed: the checks in OBSERVED, each with its output. Headline: the
  runtime-user pin passes on this branch and **fails** when a `USER` line is put
  back (a red run I captured, not a green one I assumed); the dev-host silence
  assertion **fails** when a warning is added to the absent-file branch; the
  options-bridge file is 10 passed where `develop` has 8; the full suite is
  `1868 passed, 1 failed` against `develop`'s `1867 passed, 1 failed` — the same
  pre-existing, time-dependent failure, reproduced on a pristine `develop`
  worktree and filed under FINDINGS, not fixed.

OBSERVED — actions you took and results you saw
  - Read the issue and its comments (`gh issue view 86 --repo jptrsn/sonduit
    --comments`), then checked the repo for the unit issue the owner's comment
    describes → none open, so the issue body is the spec. Read `AGENTS.md`,
    `.agent/invariants.md` (invariants 15, 18, 20 and the index row),
    `.agent/blockers.md` (B1/B2/B3 — none is this defect), and every file the
    change touches.
  - `grep -rn "uid 1000\|useradd\|USER sonduit\|sonduit:sonduit\|non-root"`
    across the tree → the runtime-user claim lives in exactly four places:
    `app/Dockerfile` (the directives plus two rationale comments),
    `.agent/invariants.md` invariant 20's WHY, and one stale comment each in
    `backend/tests/test_app_packaging.py` and (by implication) the entrypoint's
    contract. Verified separately that no user-facing doc claims a non-root
    image: `grep -rn "uid 1000\|non-root\|USER sonduit" docs README.md` → zero
    hits, so no doc edit was needed. The only other `non-root` text is two
    `.ai-dlc/backend-foundation` spec lines — spec-chain history in a directory
    AGENTS.md reserves to the maintainer, left alone.
  - Edited `app/Dockerfile`: dropped `useradd --uid 1000 --create-home sonduit`
    and `chown sonduit:sonduit /data`, kept `RUN mkdir -p /data` for the compose
    and dev-host path, and replaced both stale rationale comments with the
    Supervisor-file-model WHY (citations as the issue recorded them from
    `home-assistant/supervisor@main`). The `CMD` string is untouched — the diff
    shows it only as context, with no changed line in it.
  - `cd backend && uv run pytest tests/test_ha_options.py tests/test_app_packaging.py -q`
    → `25 passed`. Then the new test alone with `-rs` → `1 passed` and **no**
    skip line, i.e. the chmod-`000` file really was unreadable to this uid and
    the WARNING branch was taken rather than skipped.
  - **Red run for the new pin** (a pin that only ever passes proves nothing):
    appended `USER sonduit` to `app/Dockerfile` and ran
    `uv run pytest tests/test_app_packaging.py::test_dockerfile_runs_as_root_for_the_supervisor_file_model`
    → `FAILED … app/Dockerfile drops privileges again (USER sonduit) — see #86:
    a non-root runtime cannot write the root-owned, bind-mounted /data nor read
    the 0600 /data/options.json`. Restored afterwards; `git status --short`
    lists only the four intended files.
  - **Red run for the silence assertion**: temporarily added a
    `logger.warning(...)` to the new `FileNotFoundError` branch →
    `test_missing_options_file_leaves_environment_untouched` **failed**
    (`1 failed, 9 passed`), so the dev-host-noise guard is the assertion that
    catches it. Restoring that file took two tries (a stray `git checkout`
    reverted the real change once); the final `backend/app/ha_options.py` is the
    intended one — `grep -n "FileNotFoundError\|UnicodeDecodeError\|OSError"`
    shows all three clauses in order, and the bridge suite re-passes.
  - Checked the final exception order against `UnicodeDecodeError`'s MRO
    (`OSError → UnicodeError → UnicodeDecodeError`): the `UnicodeDecodeError`
    clause is written **before** the `OSError` clause, and the comment says why.
    An undecodable file therefore keeps its own warning shape instead of being
    reported as an unreadable one.
  - `cd backend && uv run pytest -q` (full suite, after the change) →
    `1 failed, 1868 passed, 5 warnings in 209.85s (0:03:29)`. The one failure is
    `tests/test_surprise.py::test_a_fully_excluded_user_answers_an_empty_draw`.
  - **Proved that failure is not mine**: throwaway worktree at pristine
    `develop` (`git worktree add /tmp/sonduit-base develop`, sharing this venv),
    same test → `FAILED` with the same assertion
    (`{'items': [ … curated tracks … ]} != {'items': []}`). Worktree removed
    afterwards (`git worktree remove --force` + `prune`). Mechanism:
    `backend/app/api/surprise.py:176` calls
    `history.recently_played_set(..., now=history.now_utc())` — the **real
    clock** — while `test_surprise.py:63` pins `NOW =
    "2026-12-02T12:00:00.000000Z"` and seeds the exclusion rows at
    `stamp(days=1)`; once the wall clock passes 2026-12-09T12:00Z those rows
    fall outside the `SURPRISE_EXCLUDE_DAYS = 7` window, nothing is excluded,
    and the "fully excluded" arm draws the corpus. Unrelated to this unit;
    filed, not adjusted.
  - `python3 scripts/check_contract_consistency.py` →
    `PASS: 3 contract-consistency finding(s) across 64 spec documents`. The
    three are the same pre-existing single-mention WARN advisories naming
    **other** units' fields (`async_step_finish_auth`, `bridge_disabled`,
    `get_homeassistant_system_user`) — byte-identical to the run captured on the
    clean branch before editing. No unit spec exists to scope the run with
    `--unit`, so it ran corpus-wide.
  - `python3 scripts/test_build_workflow.py` and `python3 scripts/test_factory_gate.py`
    → `ALL PASS` on this branch, and also on a pristine `develop` worktree
    (checked both trees so "ALL PASS" is not a claim this diff could have
    broken silently). Both are read-only structure checks; run because the
    Dockerfile/`app/config.yaml` shape they pin is part of the packaging
    contract this unit touches.
  - Confirmed the frozen packaging contract is undisturbed:
    `test_dockerfile_cmd_runs_the_options_bridge_entrypoint` and
    `test_entrypoint_execs_the_verified_uvicorn_form` both pass, and the
    Dockerfile's `CMD` string is unchanged — only its rationale comment was
    rewritten, because fork (a) makes the EACCES/restart-loop reason
    historical while runtime immutability stays the requirement.

NOT VERIFIED — implemented but not exercised, and why
  - **The criterion this issue exists for: a Supervised install of the rebuilt
    image reaching "Application startup complete" and leaving state `error`.**
    That needs `docker build` and an HAOS/Supervised instance; this repo's
    tests-only device policy (2026-10-12) excludes container work from
    unattended runs, so it belongs to the operator's 1.0.1 trial on #79. No
    image was built, run, pulled, or inspected.
  - **`/data` writability under the Supervisor's bind mount.** The fix is a
    reasoning result about the Supervisor's file model (root-created data
    directory, no chown in the mount path, 0600 root-owned `options.json`,
    citations as the issue recorded them); I did not re-read that source or
    reproduce the mount locally. The pin added here asserts the Dockerfile
    shape, not the mount outcome.
  - **The WARNING on a real HAOS install.** Exercised here only through a
    chmod-`000` temp file — the same `OSError` shape with a different owner.
    Under fork (a) the permission case should not occur in production; the
    WARNING is defence-in-depth, as the issue's own note says.
  - **AppArmor (`protected: true`) interaction** — excluded by the issue's own
    scoping; no profile work and no `apparmor` key in `app/config.yaml`.
  - **The 1.0.1 bump, the `v1.0.1` tag, `release/v1.0.1`, and the builder's
    multi-arch re-publish.** Human release duties downstream of this unit.
    `app/config.yaml` `version` is deliberately still `"1.0.0"`, because
    `build-image.yaml`'s guard requires tag == config version and a bump here is
    a release decision, not a code fix.

DEVIATIONS — anything not done as the unit specified
  - **Invariant 20's WHY text is not amended, per the owner's split of duties.**
    Invariant 20 still says the runtime re-sync "fails with EACCES on the
    root-owned `.venv`" at uid 1000. Under a root runtime that specific failure
    no longer occurs — the re-sync would *succeed* and mutate the baked venv,
    which is the stronger reason `--no-sync` stays. The issue's triage names
    that amendment as the owner's human edit during elaboration and AGENTS.md
    reserves `invariants.md` to the maintainer, so the sentence is left for the
    owner and flagged in the PR body. The two code/test comments the owner did
    name are updated.
  - **Two comment lines beyond the named edits.** The `test_app_packaging.py`
    module docstring gained a bullet naming the new pin's WHY, so the file that
    already documents which HA-docs requirement each pin guards stays complete.
    No other file touched.

GATES
  cd backend && uv run pytest -q:
    "1 failed, 1868 passed, 5 warnings in 209.85s (0:03:29)"
    The single failure is the pre-existing `test_surprise.py` time-dependent
    failure reproduced on pristine `develop` (see FINDINGS). `develop`'s own
    baseline on this host was `1867 passed, 1 failed`; the delta is exactly the
    one test this unit adds plus the one existing test's assertions extended.
    The warning tail is the same 5 pre-existing warnings — none from a file this
    unit touched.
  cd backend && uv run ruff check .:  "All checks passed!"
  cd backend && uv run ruff format --check .:  "144 files already formatted"

UNKNOWN — behaviour you could not explain
  - Whether the rebuilt image's HEALTHCHECK still answers on a real HAOS
    install under a root runtime. It is a plain `urllib` GET as whatever uid the
    container runs and nothing in the code depends on uid, but that is
    reasoning, not observation (see NOT VERIFIED).

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - **Contract source.** No unit spec exists for #86, so the issue body's
    Scope / Non-goals / Acceptance Criteria plus the owner's comment decisions
    were the contract, and nothing those sections excluded was touched.
  - **"One WARNING" means one call site, not one message.** The requested
    distinction between absent and present-but-unreadable required splitting
    the existing `except (OSError, UnicodeDecodeError)` clause: the
    `FileNotFoundError` half stays silent, the remaining `OSError` half warns
    once naming the path, and the `UnicodeDecodeError` half keeps its own
    message (it is an `OSError` subclass, so clause order decides). Every
    branch still returns `{}` and logs at most one line, so invariant 20's
    degrade semantics are unchanged.
  - **The unreadable-file test skips under root.** `chmod 000` does not make a
    file unreadable to uid 0, and this fix's whole point is a root runtime; a
    root CI runner would otherwise fail an assertion that cannot happen. The
    test skips with a stated reason instead of reporting a false green. On this
    dev host (uid 10001) it runs and passes.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - None added, and none of B1/B2/B3 is this defect: the issue itself notes this
    finding is not a `blockers.md` entry (that file is for defects deliberately
    left unfixed, and a fix path now exists), and the owner agreed. B2's
    tripwire test stays green in the full run.
  - **FINDING (not fixed), for the maintainer:**
    `tests/test_surprise.py::test_a_fully_excluded_user_answers_an_empty_draw`
    is red on pristine `develop` (`d611ca6`) as of 2026-12-09T20:40Z and stays
    red until either the fixture's frozen `NOW` moves or the route gains a
    clock seam. It does mean `software-factory/tests` publishes `failure` for
    this PR's head, which the delivery watchdog reads — a human needs a separate
    fix before the merge gate can close. Out of #86's scope, so not touched.