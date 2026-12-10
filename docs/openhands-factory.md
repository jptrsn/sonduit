# Software Factory operations (sonduit)

The single source of truth for **how** sonduit work gets built: the queue
protocol, the branch model, the five automation stations and their exact
settings, and the CI contract they all key off. Written 2026-11-23 during the
opencode/AI-DLC → OpenHands transition.

`docs/openhands-handoff.md` records the *transition* (what changed in the repo
and what the first OpenHands session was asked to verify). Where the two
disagree, **this file wins** — the handoff's onboarding checklist assumed a
deployment shape this Agent Canvas does not provide, itemised under
[Deviations from the handoff checklist](#deviations-from-the-handoff-checklist).

What stays unchanged, and authoritative: the AI-DLC spec chain
(`project_specification.md` §6 → `.ai-dlc/<intent>/intent.md` →
`.ai-dlc/<intent>/unit-NN-*.md` → `.agent/invariants.md` →
`.agent/blockers.md`). The factory **executes what elaboration produced and
nothing else**. Elaboration stays attended and human-led.

## Branch model (gitflow)

| Branch | Role | Written by | Merged into |
|---|---|---|---|
| `main` | released, stable. **No direct pushes.** | the release merge only | — |
| `develop` | daily integration — the factory's base branch | factory PR merges (squash) | `main` via `release/*` |
| `factory/issue-<n>` | one unit's work branch | `github-issue-to-pr` | `develop` (squash) |
| `release/v*` | release candidate; version bumps, docs | a human | `main` **and** back into `develop` |
| `hotfix/*` | production fix cut from `main` | a human | `main` **and** back into `develop` |

Two choices worth their WHY, because both look like shortcuts:

- **`main` has no push-triggered CI.** A docs-only commit once turned `main`
  red on a push-triggered run with nothing to merge-gate (2026-11-17). `main` receives only already-gated merges; it gets its checks
  from the `release/*`/`hotfix/*` PR that brought the change.
- **Merge method is squash, always.** The delivery watchdog only speaks
  `merge_method: "squash"`, and one commit per unit on `develop` is what keeps
  a unit's contract (frozen names, command strings, invariant citations)
  reviewable as one diff. Pre-transition history used merge commits; new
  history does not.

`factory/issue-<n>` is a hyphen, not `factory/issue/<n>`. That is not a style
call: the watchdog, the review gate, and the developer station's own
"which PR belongs to which issue" match all use `^\Q<branch_prefix>\E-\d+$`.
`factory/issue/42` never matches, so a PR named that way can be reviewed
forever and never merge.

## The queue protocol

```
[human, attended]      elaborate the intent → intent.md + unit specs (forks approved)
[human]                python3 scripts/emit_unit_issues.py --intent <slug> --dry-run → read → re-run
                          ↓ issues labelled `sonduit-unit`, unlabelled beyond that
[github-issue-triage]  sonduit-triage-gate gates them one at a time → `ready-for-dev`
[github-issue-triage]  `qa-defect` issues (human-filed via the QA defect
                       template) → defect lane: verify, dedupe, type=Bug,
                       assessed priority → `ready-for-dev` even while a
                       unit build is in flight
[github-issue-to-pr]   sonduit-issue-to-pr builds it → push `factory/issue-<n>` → PR (ready)
                          → adds `openhands-review` to the PR
[github-pr-reviewer]   sonduit-reviewer verdict on the exact head (+ deletes `openhands-review`)
[CI: factory-gate.yaml]  the verdict token becomes `software-factory/review` on the exact head
[CI: ci.yaml factory-tests] the Actions runs become `software-factory/tests` on the exact head
[github-delivery-watchdog] squash-merges to `develop` when every gate is green
[human]                close the issue, sync unit `status: pending → completed` + the backlog row
[any agent]            `needs-human` — terminal until a human clears it
```

### Labels (the whole vocabulary — do not add to it)

| Label | Applied by | Meaning |
|---|---|---|
| `sonduit-unit` | `scripts/emit_unit_issues.py` | issue projected from an elaborated unit spec |
| `qa-defect` | the reporter, via `.github/ISSUE_TEMPLATE/qa-defect.yml` | a QA-reported defect; triage's defect lane gates it |
| `ready-for-dev` | `github-issue-triage` only, gated | developer trigger; one build in flight per scan |
| `openhands-review` | developer on its PR; developer re-applies it after a revision | reviewer trigger; the reviewer **deletes** it after publishing |
| `needs-human` | any agent | escalation; terminal until a human clears it |
| `priority:low` / `medium` / `high` | `github-issue-triage` | catalog triage's own labels, cosmetic here |

`ready-for-dev` and `openhands-review` are deliberately not maintainer-applied.
An agent cannot revoke either, so a human who labels something `ready-for-dev`
has started a build they cannot stop from the label alone.

### The two intake lanes

1. **QA defects** (label `qa-defect`, human-filed) → triage's defect lane →
   developer's **Defect mode**: reproduce, minimal fix, regression test →
   same `factory/issue-<n>` → review → gate → watchdog path, merging to
   `develop` and riding the next `release/v*`. Defects are **not serialized
   against the unit lane** — gitflow keeps them independent, and the
   watchdog's `mergeable` check is what stops two fixes colliding; when it
   skips a non-mergeable head, the rebase that follows is a human or
   attended act — no station dispatches on merge conflicts.
2. **Unit issues** (AI-DLC spec chain via `emit_unit_issues.py`) → the
   serialization rules below, unchanged.

### Serialization — what actually enforces it (unit lane)

One unit in flight is a process **invariant**, not a preference: a unit builds
on the merged interface of its predecessor, so parallel units corrupt the
frozen-contract chain. Four mechanisms hold it, and it matters which one does
the work:

1. **The triage gate's first rule.** The gate applies nothing that scan when
   any open PR's head ref starts with `factory/issue-` for an issue that is
   not a `qa-defect` issue (an unlabeled or unreadable link fails closed), or
   any open issue carries `ready-for-dev` and is not a `qa-defect` issue.
   This is the primary mechanism. Defect-lane artifacts do not count toward
   the unit invariant — that is the lane independence promised above.
2. **`github-issue-to-pr`'s own selection** — it builds an issue only when the
   trigger label is present *and* no open PR has head ref
   `factory/issue-<that number>`, and it dispatches in ascending issue number
   (`priority:high` first). So a second unit cannot start while the first has a
   PR, and the oldest eligible unit always wins.
3. **The developer never removes `ready-for-dev`** (no catalog station does).
   So if the issue is still open *and* still labelled when its PR merges, the
   next scan starts a **second conversation for the same unit**. Closing the
   issue on merge is not bookkeeping — it is part of the mechanism.
4. **`Depends on:`** — the real backstop, now that the emit script writes the
   line the station actually parses (see gotchas).

`max_new_per_run: 1` on the developer and reviewer is a **backstop**, not the
mechanism: it caps conversations per scan (defaults are 3 and 2), so a bug in
1–3 cannot leak two builds in one tick.

### Verified behaviour of the catalog stations

Read from the bundles actually running in this deployment, not from the docs.
Each of these has a consequence:

- **The review → revise → re-review loop closes itself.** When
  `software-factory/review` is `failure`/`error` on a PR's current head, the
  developer station dispatches a *revision* conversation for that PR (chosen
  from open PRs, not from labels), whose prompt tells the agent to push to the
  existing branch and **remove and re-apply `openhands-review` itself** so the
  exact new head gets reviewed again (`github-issue-to-pr` `worker.py:60`). The
  reviewer's delete-after-publish is the mechanism, not a defect: it makes a
  re-review a fresh request against the new head rather than a stale label.
- **A red head is skipped, not queued** — `_gate_head` runs before any
  conversation is spent. If the reviewer skipped a head because CI was red, the
  label is already gone and nothing re-adds it: that one case *is* manual (fix
  CI, then a human re-adds `openhands-review`).
- **Nothing marks a PR ready.** With `pullRequestMode: draft` a PR would be
  unreviewable forever (the scheduled scan skips a draft that is neither
  labelled nor explicitly requested) and unmergeable forever (the watchdog
  requires `not pr["draft"]`). No station transitions draft → ready, so `draft`
  is a one-way door: the developer station runs `pull_request_mode: ready`.
- **The reviewer may only publish a review.** The station prompt forbids commit
  statuses, Checks, extra issue comments and **label changes**
  (`pr-reviewer/main.py:955-957`), so the reviewer cannot label its own park: it
  parks by ending the body with `🛑 MAINTAINER DECISION REQUIRED`, which the worker
  recognises at `worker.py:463` and clears `openhands-review` for. The two statuses
  are published by `factory-gate.yaml` and `ci.yaml`, not by any station.
- **The watchdog's CI rule fails open on an empty `required_workflow_ids`.**
  `ci_passed()` is `set(required) <= ran and all(completed and success)`. With
  no required ids *and* no runs for the head, both halves are vacuously true and
  it answers "CI passed". So naming the CI workflow (`382733494`) in
  `required_workflow_ids` is **not optional**. It is what turns "no evidence"
  into "not merged" — and because the catalog form cannot set it
  (`docs/openhands-factory-learnings.md` §7), confirm it is actually present in
  `config.json` rather than assuming the form saved it.
- **`base_branch` is not a catalog form field.** Every station reads
  `config.get("base_branch") or repository.default_branch`, so pointing them at
  `develop` means editing `config.json` in the uploaded tarball. A `PATCH`
  carrying a `config` key is rejected ("Only plugin-spec automations can update
  config"). Every station here is therefore a **raw tarball**, not a catalog
  form instance — which is also why `$F create` cannot make sonduit's stations
  (see [Changing a station](#changing-a-station)).

### Gotchas that cost time

- **`Depends on:` must be literal.** `dependencies_complete()` parses
  `^Depends on:` (MULTILINE). A `**Depends-on:**` label reads fine to a human
  and is invisible to the station, silently disabling the chain check. The
  emit script's output is pinned against that regex; don't prettify it.
- **A closed issue only counts as *completed*.** The check is
  `state == closed and state_reason == "completed"`. Closing as `not planned`
  blocks every downstream unit with no visible cause.
- **One identity for the whole factory.** Every station authenticates as
  `jptrsn` — one agent profile, one GitHub secret in this deployment. Two
  consequences, both accepted: GitHub downgrades the reviewer's approval to
  `COMMENTED` because the account authored the PR (the producer reads the review
  **body**, so the verdict still counts), and no independent reviewer exists —
  which is why admin enforcement stays on.
- **Commit statuses are append-only.** `DELETE /statuses/{sha}/{context}`
  answers 404; a wrong status is only fixed by the next correct one.
- **A status description is ASCII-only.** `POST /statuses/{sha}` 422s with
  "Description doesn't accept 4-byte Unicode", and the reviewer's verdict tokens
  are emoji. The verdict decides the *state*; it must never reach the
  description.
- **The deployment's fine-grained PAT cannot read check runs.** Observed at this
  station: `GET /commits/{ref}/check-runs` answers `403 Resource not accessible
  by personal access token`, and the GraphQL `statusCheckRollup … isRequired`
  query 403s the same way, while Actions (`/actions/runs?head_sha=`) and
  `POST /statuses` both work. The reviewer bundle's `check_runs()` docstring is
  the source for the boundary: a fine-grained PAT is refused even with Actions
  and commit-status reads, and **a classic PAT needs the whole `repo` scope** —
  GitHub's own Checks reference states it for a private repository, so the read
  is reachable that way and the fallback here is a workaround for this token,
  not a permanent limit. The token UI offers no "Checks" toggle for a personal
  fine-grained PAT, so there is nothing to enable short of switching token
  types. Every gate here therefore derives from Actions runs and commit
  statuses: the tests gate by design, and the reviewer's head gate by degrading
  to the Actions rollup when the check-run read is refused
  (`check_run_signal: unavailable`, `fallback: actions_rollup`). A degraded scan
  still fails closed — a failed or unfinished Actions run classifies as blocked
  or waiting, and only a 401/403 on the check-run read degrades. The residual
  blind spot is check runs from an installed GitHub App, invisible to this token
  either way.
- **A raw tarball station with `agent_profile_id: null` stalls** ~450 s in
  "Starting automation" and usually fails. Every station here carries the
  deployment's profile id.

## Stations

Five stations, all tagged `software-factory`, all scoped to `jptrsn/sonduit`
alone, all with `github_token_secret: GITHUB_PERSONAL_ACCESS_TOKEN`, all on the
deployment's single agent profile. Ids live here because a station is found by
id, not name — update this table on every change.

| Station | Id | Schedule | Identifying settings |
|---|---|---|---|
| Issue triage | *triage* | `*/5 * * * *` | gate: `sonduit-triage-gate`, `base_branch: develop` |
| Issue to PR (developer) | *developer* | `*/15 * * * *` | `trigger_label: ready-for-dev`, `branch_prefix: factory/issue`, `review_label: openhands-review`, `pull_request_mode: ready`, `max_new_per_run: 1`, `base_branch: develop` |
| Code review | *reviewer* | `*/5 * * * *` | `trigger_label: openhands-review`, `trigger_reviewer: openhandsbot`, `github_token_secret: GITHUB_BOT_TOKEN`, `max_new_per_run: 1`, `review_tone: thorough`, `base_branch: develop` |

The reviewer runs as **`openhandsbot`** (a write collaborator) while the developer
authoring the PRs runs as **`jptrsn`**. That split is required, not cosmetic:
GitHub rejects `APPROVE`/`REQUEST_CHANGES` from a PR's own author, so with a single
identity every review is `state=COMMENTED` and no verdict can ever be adopted.
| Delivery watchdog | *watchdog* | `*/5 * * * *` | `branch_prefix: factory/issue`, `required_workflow_ids: [382733494]`, `base_branch: develop` |

Stations are **org-wide, one per template**, while the catalog form takes a
`repos` list. Anything that must differ per repository — `branch_prefix`,
`required_workflow_ids` — is therefore stored as a `{"owner/repo": …}` map in
`config.json`, resolved by `_per_repository()`. A scalar station-wide value here is
a bug. Only `jptrsn/sonduit` is wired today; the other repositories were removed so
this pipeline could be validated in isolation.

The per-role profiles and least-privilege tokens in the handoff checklist are
not expressible in this deployment: one profile, one secret, every station.

`review_tone: thorough` and `max_new_per_run: 1` on the reviewer are choices,
not defaults (defaults are `concise` and `2`): this repo's review contract is
evidence adjudication against a frozen spec, and a scan that reviews two PRs at
once has already broken the invariant.

### The two commit statuses are the loop's wiring

Nothing else connects the stations, and **no station publishes them**: no
shipped template posts these contexts (verified across the catalog and every
deployed bundle — `docs/openhands-factory-learnings.md` §1). The two workflows in
this repository are the only publishers, on the **exact head SHA**, because every
reader keys on the head.

| Context | Source of truth | Read by | Effect |
|---|---|---|---|
| `software-factory/review` | newest reviewer **review body** on the head | developer (revision loop), watchdog | `failure`/`error` → developer revises the PR; `success` → merge-eligible; `pending` → inert |
| `software-factory/tests` | the head's GitHub Actions runs | watchdog | must be `success` to merge |

Verdict mapping: `✅ APPROVED` → `success`, `🔄 CHANGES REQUESTED` → `failure`,
`⏸ INCONCLUSIVE` and `🛑 MAINTAINER DECISION REQUIRED` → `pending` (a verdict
the developer cannot act on must not burn a turn). A head with no review gets
**no status at all** — a `pending` on every unreviewed PR advertises a gate that
has not run. For the tests gate the same rule holds in the other direction: a
required workflow that merely *never ran* is `pending`, never `failure`, so a
developer is never blamed for a workflow that does not trigger on the branch
shape.

The producer also holds the loop's only stop-loss: the same verdict more than
twice across successive heads of one PR pins `software-factory/review` at
`pending` with `blocked: … needs a maintainer`, so a blocker the developer
*cannot* fix (a host-only device pass, a spec question) stops spending
runtimes. Dismissing the stale review and re-requesting one resets the count.

`software-factory/tests` is derived from Actions for the same reason the
watchdog reads Actions: if the two derived their CI verdict differently, the
status the producer publishes and the check the watchdog performs would
disagree, and the disagreement would look like a stuck unit.

## CI contract (`.github/workflows/ci.yaml`)

Seven gates: backend trio (`pytest -q`, `ruff check .`, `ruff format --check .`)
and frontend quartet (`test:unit`, `lint`, `build`, `test:e2e`). Triggers mirror
the gitflow table: `pull_request` into `develop`/`main`, `push` on
`develop`/`release/*`/`hotfix/*`, `push` on `v*` tags, no `main` push trigger.

Branch protection on `develop`/`main` should require exactly `CI / gates`,
`CI / frontend`, `CI / e2e` — and **not** the two status contexts: the
producer only publishes them on `factory/issue-*` heads, so requiring them
would leave human, release, and hotfix PRs stuck at `expected` forever; the
watchdog is what enforces those. **Job names are load-bearing** — the
required check string is `<workflow name> / <job name>` — and the `CI / …`
prefix also keeps the producer's own contexts out of
`required_workflow_ids`.

**Current state (2026-11-23): no rule is applied, and none can be.** This
repo is private on the free plan — GitHub answers any branch-protection
call with `403` ("Upgrade to GitHub Pro…"), admin included, so neither an
agent nor a maintainer can read or set `required_status_checks.contexts`.
The paragraph above is therefore the *intended* state, pending a plan
upgrade (an unchecked Human duty below); until then the gates are enforced
by watchdog and convention only, not by the platform.

Divergence from handoff checklist item 5 (mirror CI into the sandbox
toolchain): not done. CI is the single definition of green; the developer agent
reads `ci.yaml` from the repo. Duplicating the toolchain into a station config
creates two definitions of green that will drift.

## Human duties (never delegated to an automation)

- **Elaborate** the intent — attended, primary-source verified, forks approved.
- **Emit** issues from the elaborated chain; never hand-author a unit issue.
- **File QA defects** through the `qa-defect` issue template during QA runs —
  one defect per issue, observed behaviour with repro steps. Triage verifies,
  sets the issue type to `Bug`, assesses the applied priority (the template's
  severity field is advisory), and releases the fix through the factory.
- **Close** the merged issue as *completed*, then sync the unit spec's
  `status: pending → completed` and the backlog row
  (`.ai-dlc/<intent>/.issue-map.json` holds slug → issue number; it is
  gitignored — GitHub owns the truth).
- **Re-add `openhands-review`** when a review was skipped on red CI, or when a
  revision conversation died before re-applying it.
- **Re-pin the triage readiness pin** after any merge that changes the blob of
  `.agents/skills/sonduit-triage-gate/SKILL.md`. The publisher pins that file
  by blob SHA in `publisher-config.json` on the station host — outside version
  control, so no CI job can carry it — and a stale pin fails closed silently:
  `ready-for-dev` is withheld from every issue and both lanes stall. Resolve
  the blob against the **default branch**, not `develop` by name:
  `writer_policy_allows()` fetches the file with no `ref`, so they coincide
  only while `develop` *is* the default branch. Re-verify whenever the default
  branch changes.
- **Own** `invariants.md`, `blockers.md`, and spec changes — including approving
  any invariant a PR proposes to append (the reviewer flags it, because it binds
  every future session).
- **Apply branch protection when the plan allows** (unchecked as of
  2026-11-23 — free plan rejects the API with `403`): rules on `develop`
  and `main` requiring exactly `CI / gates`, `CI / frontend`, `CI / e2e`,
  `software-factory/*` **not** among them. Until applied, nothing on the
  platform enforces the CI gates.
- **Release**: cut `release/v*`, merge to `main`, tag. `main` is never an agent
  write.
- **Container and live checks**: `docker build` / `docker compose up` and the
  HA/MA smoke checklists (`docs/ha-bridge.md`) — tests-only device policy,
  decided 2026-10-12, unchanged. Agents list them under NOT VERIFIED.
- If a live MA/HA instance is ever used: it holds the real curated library —
  **read freely, never modify**.

## Deviations from the handoff checklist

| Checklist item | Here | Why |
|---|---|---|
| Profiles `factory-triage` / `-developer` / `-reviewer`, three least-privilege tokens, MCP split (docs-mcp for the reviewer only) | one agent profile, one `GITHUB_PERSONAL_ACCESS_TOKEN`, every station | the deployment exposes a single profile and a single GitHub secret; there is no per-role profile to select |
| Four automations | five | a second deterministic station publishes the two commit statuses: the reviewer is forbidden to, and the developer's revision loop needs a `failure` on the exact head to fire |
| `branchPrefix: factory/issue` **and** branches named `factory/issue/<n>` | branches `factory/issue-<n>` | every reader matches `^<prefix>-\d+$`; the documented branch name can never merge |
| PR mode *Ready for review* | same (`ready`) | and load-bearing: `draft` is a one-way door here — nothing transitions draft → ready |
| Concurrency cap 1 "if the form exposes a cap" | `max_new_per_run: 1` on developer and reviewer | it does; a per-scan cap is the strongest available lever |
| Review tone strict | `review_tone: thorough` (strictest offered) | closest available |
| Check frequency `*/5` for all four | `*/15` developer, `*/5` rest | the developer's scan is the expensive one; 15 min is invisible against a per-unit build |
| Sandbox mirrors the CI toolchain | does not | CI is the single definition of green |
| Labels "already created — verify" | verified present 2026-11-23 | plus descriptions, so the owners are unambiguous |

## Changing a station

`$F` = the software-factory skill's `scripts/factory.py`, with the three secret
names named in the command line so the agent server injects them, and
`OPENHANDS_HOST` = the automation backend URL.

| Want | Do |
|---|---|
| schedule / timezone | `PATCH /api/automation/v1/{id}` with `{"trigger": {...}}` |
| any config value (labels, prefix, tone, cap, `base_branch`, workflow ids) | edit `config.json`, `tar czf` the bundle, `POST /api/automation/v1/uploads?name=…` with `Content-Type: application/gzip`, then `PATCH /{id}` with the new `tarball_path` |
| run it now, once | `POST /{id}/dispatch`, then `GET /{id}/runs` |
| what it actually did | the run workspace holds the live `worker.py` + `config.json`; worker stdout in `bash_events` is encrypted, so read the bundle instead |

> **`$F create` / `$F tune` cannot manage sonduit's stations.** They build the
> tarball from the catalog manifest, which has no `base_branch` or
> `required_workflow_ids` field — so they would silently restore
> `default_branch` (`main`) and drop the CI gate. And the service de-dupes on
> template id, so `create` can return an existing station for the same template
> rather than making a sonduit one. Every station here is a raw tarball
> (`template: null`); treat the tarball edit above as the only supported path,
> and never run `$F tune` on a sonduit station.

## Onboarding probe (run once after any change to triage or the skills)

The handoff checklist's step 7, as an executable check:

1. Open a throwaway issue titled `triage probe`, body empty, labelled
   `sonduit-unit` **only**.
2. `POST /{triage id}/dispatch`, wait up to ~12 minutes (or re-dispatch).
3. **Expected:** the gate comments and applies `needs-human`. It must **not**
   apply `ready-for-dev` — there are no spec pointers and no criteria.
4. If it *does* apply `ready-for-dev`, remove the label immediately, record the
   comments verbatim with timestamps, leave the probe at `needs-human`, and fix
   the skill before running any real unit.
5. Close the probe as *completed*, so it cannot block a dependency chain.
