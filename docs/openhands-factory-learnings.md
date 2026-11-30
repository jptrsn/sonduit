# Software Factory — verified learnings

Every entry below was confirmed by reading the deployed automation bundles, the
catalog manifests, or the two repo-side workflows. Each names **where the detail
lives** so it can be re-checked instead of re-derived. Anything not listed here is
an assumption, not a fact.

Bundle paths are inside the station tarball
(`GET http://127.0.0.1:8000/api/automation/v1/{id}/tarball`, header
`X-Session-API-Key: $OPENHANDS_AUTOMATION_API_KEY`) — **not** `/v1/{id}`, which
returns the stale template config. Read the tarball.

| Station | Id | Credential |
|---|---|---|
| issue-to-pr (developer) | `18935adc-0649-4af0-b0a4-b096bac7b28f` | `GITHUB_PERSONAL_ACCESS_TOKEN` (jptrsn — PR author) |
| pr-reviewer | `e886261b-4282-4333-b90a-8bb9a39a522e` | `GITHUB_BOT_TOKEN` (openhandsbot — reviewer) |
| issue-triage | `604bf539-22fb-4c2e-aa78-8b53ce497111` | `GITHUB_PERSONAL_ACCESS_TOKEN` |
| delivery-watchdog | `76a06f4e-2ebe-4521-a491-f0fb1d1f2638` | `GITHUB_BOT_TOKEN` |

Two identities are **required**, not cosmetic: GitHub rejects
`APPROVE`/`REQUEST_CHANGES` from a PR's author, so a single-identity setup can
only ever produce `state=COMMENTED`. The bot must be a write collaborator
(`GET /repos/jptrsn/sonduit/collaborators/openhandsbot`).

---

## 1. Nothing official publishes `software-factory/*` — the two workflows do

`grep -ril "software-factory"` across all 30 catalog manifests and every deployed
bundle finds the contexts only as **reads**: developer `worker.py:141`, watchdog
`worker.py:56`. There is **no** `POST .../statuses` anywhere in the shipped
package, and no `github-review-status` template in this installation
(`@openhands/extensions` 0.44.0, which is npm latest). The upstream station list
says the reviewer "records exact-head review and test statuses"; **that is
aspirational, not shipped**.

Therefore `.github/workflows/factory-gate.yaml` (publishes
`software-factory/review`) and the `factory-tests` job in
`.github/workflows/ci.yaml` (publishes `software-factory/tests`) are load-bearing,
not optional. Deleting either stops every merge.

Both publishers are scoped with
`startsWith(github.event.pull_request.head.ref, 'factory/issue')`. Without that
scope every human PR gets an unsatisfiable `pending` check and can never merge —
this is exactly what broke PR #57 before PR #57 fixed it.

The watchdog reads `/commits/{sha}/statuses` with **no creator filter**
(`watchdog/worker.py:56`, `statuses()`), so a workflow-published status is
authoritative even though `GITHUB_TOKEN` is not the watchdog's identity.

## 2. The verdict token contract, and why wording matters

The reviewer agent writes its own verdict token; nothing appends it for the
active config. Evidence: `pr-reviewer/worker.py:181-182` reads
`config.get("structured_publication", False)` and the live config has no such key,
so the append path in `publication.py` never runs. The agent writes it because the
prompt demands it — `pr-reviewer/main.py:971-972`: *"End the review body with a
verdict on its own line: either `✅ APPROVED` or `🔄 CHANGES REQUESTED`."*

The reviewer worker then decides everything from a strict suffix test,
`pr-reviewer/worker.py:454-466`:

| Closing line | Worker result | Effect |
|---|---|---|
| `✅ APPROVED` | `approved=True` | label cleared, merge-eligible |
| `🔄 CHANGES REQUESTED` | `approved=False` | label cleared → developer revises (developer `worker.py:141-143` acts on `failure`/`error`) |
| `🛑 MAINTAINER DECISION REQUIRED` | `maintainer_decision=True` | label cleared, **no revision** — the park |
| `⏸ INCONCLUSIVE` | **recognised only if `structured_reviews`** (`:460`) | otherwise falls to `:466 return False` — label never cleared |
| anything else | `return False` at `:466` | **silent permanent stall** |

Consequences that are easy to get wrong:

- The gate must mirror these strings byte-for-byte. Teaching the gate extra
  vocabulary without the worker recognising it produces a green gate while nothing
  hands off. The fix for stale wording is always **repo-side**.
- The official prompt forbids `event: REQUEST_CHANGES`
  (`pr-reviewer/main.py:952-954`) — use `APPROVE` or `COMMENT`. A repo skill
  telling the reviewer to "submit as REQUEST_CHANGES" is a live conflict, and
  GitHub would reject a same-author rejection anyway.
- `⏸ INCONCLUSIVE` is a **dead end** under this config: `worker.py:460` is gated
  on `structured_reviews`, so it never sets `approved`, never clears the label, and
  `worker.py:1036` then suppresses any re-review of the unchanged head. Do not
  instruct reviewers to park with it.
- The reviewer worker **does** write a provenance footer to GitHub in this path
  (`worker.py:512-548`), and the review agent copies a hidden run marker
  `<!-- openhands-review-run: <conversation-id> -->` into the body
  (`main.py:784-788`, prompt step 10 at `main.py:967`). **The worker strips only
  the `LLM profile: … · Model: …` line** (`main.py:764-770`, `fullmatch` per line)
  and then does a plain `body.endswith(token)` — it does **not** strip HTML
  comments and does **not** tolerate markdown decoration. So a body ending
  `✅ APPROVED` followed by the run marker has **no verdict** as far as the worker
  is concerned.
- Therefore the gate must mirror that parse exactly and must never be *more
  lenient*. If the gate recognises a token the worker would not adopt, it publishes
  `success`, the watchdog merges, and a PR merges that no reviewer verdict
  authorised. Being **stricter** than the worker is the only safe direction (it can
  merely park a PR). `scripts/test_factory_gate.py` encodes this as a parity
  invariant over adversarial bodies and is mutation-tested against a re-permissive
  parse.

## 3. The reviewer may not write labels — so it parks with a token

`pr-reviewer/main.py:955-957`: *"The native GitHub review is the only result
channel. Do not create commit statuses or Checks, post a separate issue comment,
change labels, request…"* A skill that instructs the reviewer to apply a label
fights the station prompt and will usually lose.

Park with `🛑 MAINTAINER DECISION REQUIRED` instead. It is an official token
(`pr-reviewer/main.py:66`), recognised at `worker.py:463` **without** any
`structured_reviews` guard, so `worker.py:506-509` clears `openhands-review` and
`:510` returns `True` — the PR stops with no further build passes.

`needs-human` remains the maintainer's own kill switch, and the gate honours it
(see §5). Note `AGENTS.md` claims "`needs-human` from anyone is terminal": that is
true only because the gate now reads it. **No automation reads it** — grep for
`needs-human` across all four bundles returns zero hits.

## 4. The maintainer handoff cannot notify you

`worker.py:470` gates the handoff on `(approved or maintainer_decision)` **and**
`_linked_issue_allows_handoff(pr)`, which at `worker.py:376-378` requires the PR
body to close an **issue** labelled `priority:medium` or `priority:high` — so
`priority:low` units (#45-#50) can never notify.

Even when that passes, `maintainer_handoff.py:115-119` excludes the PR author from
the roster and raises `HandoffConfigurationError` when nothing remains. With
`maintainers=jptrsn` and `jptrsn` authoring every factory PR, the roster is empty
→ the worker posts "⚠️ Automated maintainer handoff could not be completed"
(`worker.py:475-488`). **Do not set `maintainers` expecting notifications**; the
park signal is the `pending` status plus the review body.

## 5. Nothing caps review rounds — the gate does

No station has a round cap: `max_same_verdict_rounds` belonged to the deleted
custom review-status station and has no official equivalent. Because every
`failure` re-dispatches a build (developer `worker.py:141-143`), a disputed or
host-blocked PR would burn build passes forever.

Two repo-side escalations in `factory-gate.yaml` publish `pending` instead of
`failure`:

1. the PR carries `needs-human` (`PARK_LABEL`);
2. `MAX_CHANGE_ROUNDS` (default 3) heads of this PR whose newest reviewer verdict
   ended `🔄 CHANGES REQUESTED` **since the last human comment**.

Counting per **head** means re-reviewing one head cannot inflate the tally, and a
head whose latest verdict is `✅` no longer counts. The human-comment cut-off is
deliberate: it mirrors `pr-reviewer/worker.py:1015-1034`, where a human comment is
the only thing that justifies re-reviewing an unchanged head, and without it the
park would be **sticky forever** — after host QA the developer could never get
another build pass. A comment by the reviewer bot itself never resets the count.
The cap is env-driven so it can be raised without editing logic. The skill sets the
same expectation on the reviewer, but the gate is the part that actually holds.

The gate also fails **closed**: any unexpected exception posts `pending` rather
than leaving the head with no status at all, so a transient API failure cannot
silently approve, and a PR can never sit with no `software-factory/review`.

Its decision matrix lives at `scripts/test_factory_gate.py`, stdlib-only, and runs
**unguarded** as the first step of the `gates` job in `ci.yaml` (before the
greenfield check) so its result is folded into `software-factory/tests` and a
regression in this file blocks every merge.

## 6. Merging is by statuses only — never `reviewDecision`

The watchdog merges on: branch matches `^\Q<branch_prefix>\E-\d+$`, base equals
`base_branch`, not draft, mergeable, all Actions runs green,
`required_workflow_ids ⊆ ran`, and both `software-factory/review` and
`software-factory/tests` `success` on the exact head
(`watchdog/worker.py:49,56`). It **never reads `reviewDecision`** — PR #53 merged
with it absent.

So do **not** enable "require approving review" on `develop` before the bot is
proven to post `✅ APPROVED`; that strands every merge permanently. It is also
currently untestable here: branch-protection calls answer `403` with the jptrsn
PAT and `404` with the bot PAT (fine-grained, no admin).

`factory-gate.yaml` triggers on `pull_request_review: [submitted, edited,
dismissed]` so an edited or withdrawn verdict cannot leave a stale `success` — but
only for the reviewer's own reviews; see §13 for why the actor filter and the absent
`concurrency` group are load-bearing.

## 7. Catalog forms cannot set several keys we rely on

Read `setup.form.args` (top level of
`/opt/agent-canvas/node_modules/@openhands/extensions/automations/catalog/<id>/manifest.json`
— **not** under `automation`, and it is a dict of dicts keyed by arg name):

| Station | Form exposes | Missing, needed |
|---|---|---|
| `github-issue-to-pr` | repositories, triggerLabel, branchPrefix, pullRequestMode, githubTokenSecret | `max_new_per_run` → code default **3** (`issue-to-pr/worker.py:54`, enforced `:1180`) breaks serial builds |
| `github-delivery-watchdog` | repositories, githubTokenSecret, branchPrefix | `base_branch`, `required_workflow_ids` |
| `github-pr-reviewer` | + triggerReviewer, maxNewPerRun, reviewTone, maintainers | `structured_publication` |

`triggerReviewer`'s catalog default is literally `all-hands-bot`
(`github-pr-reviewer/manifest.json`) — the origin of the inert reviewer login that
sat in our config unnoticed.

**Route for any missing key:** edit `config.json`, repack the tarball
(`TarInfo` size **and** mtime), `POST /v1/uploads?name=…` with
`Content-Type: application/gzip`, then `PATCH /v1/{id}` with the new
`tarball_path`, and re-GET the tarball to confirm. `PATCH {"config": …}` is
rejected: *"Only plugin-spec automations can update config."* `factory.py tune
--set` also fails here (`factory.py:638-655,283-285`). Back up each tarball to
`.agent/backups/` first.

`base_branch` **is** honoured when present: `watchdog/github_client.py:158-159`
is `config.get("base_branch") or default_branch`. Our watchdog config omits it, so
today it tracks `develop` only because `develop` is the repository default — an
explicit key is safer.

## 8. Un-parking a PR takes a human **comment**, not just a label

`worker.py:1015-1034` (`_clarified_since`): a comment by any account other than the
reviewer bot (author and maintainer both count) is the only thing that makes
re-reviewing an unchanged head worthwhile; review replies do **not** count.
Combined with the suppression at `worker.py:1234-1237`, which runs *before*
dispatch, re-adding `openhands-review` alone does nothing.

Working sequence after host QA on the MacBook:
1. comment on the PR (what you observed, and the verdict you want);
2. remove then re-add `openhands-review` (or request a review from `openhandsbot`)
   to create a fresh trigger event.

## 9. Serial ordering is only partly native

New issues are ordered high → medium → low → unlabelled, then by number
(`issue-to-pr/worker.py:162`), but **revision passes sort by issue number**
(`:137`) — priority is ignored there. And the form cannot set `max_new_per_run`
(§7), so one scan can start three builds. Serial behaviour is therefore config
work, not a given.

A dependency counts as complete only if `state == "closed"` **and**
`state_reason == "completed"`, via `Depends on: #N` lines in the issue body.

## 10. Dispatch is idempotent, so a capacity rejection self-heals

`agent_conversation.py:243` derives the conversation id as
`uuid5(automation_id, subject)` and `:268-272` returns `deduplicated` without
POSTing when a KV record exists. A rejected start leaves no record, so the next
scan retries and any racing create collapses onto the same uuid5. Error retries are
bounded at `_MAX_ERROR_RETRIES = 2` (`:250-251`).

The Agent Server does cap concurrency (~2 running conversations; a third start
returns HTTP 429), but **no official station has throttle/`ScanBudget`/429
handling** — that mechanism belonged to the deleted custom bundles. Keep other
conversations idle during validation; a rejected start is recoverable, not lost.

## 11. Do not confuse the retired pipelines with the live one

`.agent/overnight-pipeline.md` is retired and "never to execute"
(`AGENTS.md:34`); its `VERDICT: APPROVE` block is provenance, not a contract.
`docs/openhands-handoff.md` is likewise superseded. The live contract is
`docs/openhands-factory.md`, this file, and `.agents/skills/*/SKILL.md`.

## 12. How the loop actually closes itself (verified, not assumed)

The claim "a `failure` makes the developer revise and re-apply `openhands-review`"
(`AGENTS.md`) is true, and these are the lines that make it true:

- **The developer re-adds the review label itself**, in its own prompt text:
  `issue-to-pr/worker.py:60` (*"add the `review_label` label so the exact new head
  is reviewed"*) and `:66` after opening the PR. It also reads
  `review_label` from config at `:38`. So the developer — not a station — re-triggers
  the reviewer after every revision.
- **The reviewer has a rotating unrequested-backlog scan as a backstop.** Even with
  no label and no review request, a current-head PR that is green and unreviewed is
  picked up: `pr-reviewer/worker.py:1075-1086` (`_unrequested_head`, the backlog
  classifier), `:1126-1152` (explicit candidates first, then a bounded
  `SCAN_WINDOW` slice with a persisted cursor so successive scans cover the whole
  backlog fairly), `:1207-1220` (no label, no outstanding request → candidate).
- **Red or pending heads are skipped, not queued** (`:970`, `:1288-1290`) to keep a
  backlog scan from storming blocked PRs with gate reads. That is the single case
  that stays manual — and it is why `AGENTS.md` lists a human duty to re-add
  `openhands-review` after fixing CI.

Consequence for the park design: because the unrequested scan is a real backstop, a
parked PR must reach a state the scan will not re-dispatch. `pr-reviewer/worker.py:1215-1217`
is the guard: when a head this account already reviewed comes through the scan with
no label and no outstanding request, it reconciles and **`continue`s unconditionally**
— the return value of `_finish_completed_review` is discarded, so no second review is
created whatever the verdict was. `🛑` parks durably because it also clears
`openhands-review` (`:506-510`), which routes every later scan to that guard. A body
with **no recognised token never clears the label**, so the PR keeps taking the
labelled branch instead, where `:1234` suppresses the re-review — the label then
survives forever and the PR is neither merged nor re-reviewed. That is the silent
stall this file keeps warning about, and it is why the token must be exact.

## 13. A concurrency group on the gate can strand the PR it is gating

On 2026-11-30 PR #63 sat **6h47m** with `software-factory/review = pending
("awaiting review from openhandsbot on a4bd6ba")` while the reviewer station ran
every 5 minutes and exited without starting a conversation. Nothing was broken in
the station, the token, the label, or the queue depth. The gate had blocked itself.

The chain, each link verified against the deployed bundle and the live API:

1. `factory-gate.yaml` triggered on `pull_request_review`, and **every GraphQL
   thread reply GitHub records is a review `submitted` event**. Answering four
   inline findings one-per-call posted four `COMMENTED` review objects seven
   seconds apart (09:09:05/:07/:09/:12) → four gate runs.
2. They shared one `concurrency` group. GitHub preempts the **queued** run when a
   newer one enters a group — and a queued run is preempted even with
   `cancel-in-progress: false`, which only governs *running* runs. Run #22 was
   cancelled at 09:09:10, 3s after starting.
3. A run cancelled **before its job starts publishes no check run at all**.
   `worker.py` `_gate_head` first asks GitHub which contexts are `required`; with no
   readable branch protection that set is **empty**, so it falls back to
   `_classify_all_runs` (`worker.py:750-763`), which *includes* current-head workflow
   runs whose check suite reported nothing (`_latest_workflow_runs`, `worker.py:692-722`).
   Run #22 was exactly such an orphan.
4. `NON_BLOCKING_CHECK_CONCLUSIONS = {success, neutral, skipped}` (`worker.py:33`)
   does not contain `cancelled` → `blocked` → `continue` with no conversation
   (`worker.py:1284-1300`). **The gate was waiting for a review, and a ghost run of the gate
   itself was preventing that review from starting.**

Two traps this records:

- **Diagnosing it.** `gh pr checks` and a check-run listing both look *green* — the
  ghost has no check run, which is the whole problem. Any replication of the station
  must include the unreported-suite reporter or it reports a false `green`; the bot's
  own managed gate comment (`created 06:45`, **upserted in place** at 09:15, so
  `created_at` is not the time it last spoke) is ground truth.
- **The fix is not narrowing `types`.** The burst was four `submitted` events, so
  dropping `edited`/`dismissed` would have changed nothing. `pull_request_review`
  has no actor-level filter, and a job-level `if:` produces `skipped` (harmless) but
  still enqueues preemptable runs.

So `factory-gate.yaml` now **carries no `concurrency` block at all** and filters
review events by `github.event.review.user.login == REVIEWER_LOGIN`. Dropping the
group is safe because the decision is a pure function of the PR's current
reviews/labels/comments — concurrent runs compute the same verdict and the last
`POST /statuses/{sha}` wins; `ci.yaml` has never had a group and has never raced.
The actor filter is what actually removes the no-op runs, and it is pinned to
`REVIEWER_LOGIN` by `scripts/test_factory_gate.py` so the two cannot drift.

Recovery when it has already happened: `POST /actions/runs/{id}/rerun` re-executes
the cancelled run, which publishes check runs and so stops being counted — verified
on run `46387845637`, after which the next scheduled scan dispatched the review
within one cycle. That is a one-shot repair, not a fix; the group is what created the
ghost.

## 14. Triage has a second human stop, and it is silent

The factory can park a unit in **two** places, and only one of them is the one
everyone plans for. `needs-host-tools` / `🛑 MAINTAINER DECISION REQUIRED` parks a
PR that needs a device (§3, §5). But an issue can also be refused **entry**:
`triage_publication.py` computes `decision == "decision_needed"` and then
**withholds `ready-for-dev`**, so no build conversation is ever dispatched and no
PR ever exists. Verified live on 2026-11-30 with #43, which the triage station
correctly refused because its frozen section is internally unsatisfiable: a unit
spec demands extracting four constants into a new module "verbatim, import line
only" while pinning a frozen test that `monkeypatch.setattr`s one of them **on the
importing module** — a verbatim move silently retargets that patch and the TTL
never becomes 0.

What makes this stop different, and dangerous:

- **It is terminal by fingerprint, not retried.** `_submit` (`worker.py:155`, early return at
  `:170-172`) when `<!-- triage-complete:<digest> -->` is present in the body or
  an owned comment, and the publisher writes that marker on the decision. So the
  station does **not** re-decide every 5 minutes — it will never nag, and it will
  never unstick itself. The `*/5` run reports `COMPLETED` with nothing to show.
- **No label marks it.** The publisher writes only `ready-for-dev` and
  `priority:*`; it never applies `needs-human`, and the triage prompt does not
  mention that label. After the park, #43's labels were exactly
  `['priority:low', 'sonduit-unit']` — indistinguishable from never-triaged in any
  label-based view.
- **The comment is authored as the credential owner.** The triage station runs on
  `GITHUB_PERSONAL_ACCESS_TOKEN`, so its `### Decision needed` comment appears from
  `jptrsn`, not a bot. Do not mistake it for the maintainer having spoken.
- **The only writer of `ready-for-dev` is the publisher**, never the conversation
  (`triage_publication.py:246-247`, gated on `decision == "ready"` **and**
  `writer_policy_allows`). `decision_needed` actively **deletes** the label
  (`:210-211`), so a stale readiness cannot survive a refused decision.

**Un-parking takes a human comment, not a label** — the exact shape of §8, one
station earlier. `fingerprint` (`triage_publication.py`) hashes every non-owned,
non-readiness comment, so any human comment changes the digest, the stored
`triage-complete` marker no longer matches, and the next `*/5` poll re-decides. If
the comment settles the conflict, the publisher recomputes `ready` and applies
`ready-for-dev` on its own. Applying `ready-for-dev` by hand is the wrong move: the
next poll re-decides and `:211` strips it again.

### The readiness pin is a silent kill switch

`writer_policy_allows` (`triage_publication.py:139-151`) demands
`triage_readiness_policies[repo] == {mode: "authorized-writers", files: {path: sha}}`
and then **`GET /contents/<path>` and compares `sha`**. Any mismatch returns
`False` — with no error, no log line, and no label change. So:

> Editing `.agents/skills/sonduit-triage-gate/SKILL.md` without re-pinning its blob
> SHA silently stops the factory labelling **anything** ready. The pipeline does not
> fail; it just never receives another issue.

The pin lives outside version control, in
`~/.openhands/factory-triage/publisher-config.json` (the station's
`triage_publisher_path` points at that host directory, not at the repo), so no
review diff shows it and no CI job covers it. Check it in one line after touching
any pinned file:

```
git rev-parse origin/develop:.agents/skills/sonduit-triage-gate/SKILL.md   # must equal the pinned sha
```

The config also has no `github_token_secret` fallback problem to hide behind: the
policy additionally requires `GET /collaborators/<login>/permission` to return
`write|maintain|admin`. Both checks must pass for a single label to appear.
