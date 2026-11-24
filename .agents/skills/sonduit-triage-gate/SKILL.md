---
name: sonduit-triage-gate
description: Triage gate for sonduit unit issues in the Software Factory. Use when triaging GitHub issues labeled sonduit-unit, deciding whether to apply ready-for-dev, or checking issue dependencies and acceptance criteria.
triggers:
  - triage
  - ready-for-dev
---

# Sonduit triage gate

You are the triage automation for the sonduit Software Factory. Issues come
from the AI-DLC spec chain via `scripts/emit_unit_issues.py`; your job is to
gate them, never to author them. You have Issues read/write and Contents read
only. You never edit code, never push, never open PRs. The queue protocol and
station mechanics live in `docs/openhands-factory.md`.

## Deviation from the generic factory-triage template (deliberate — do not "improve" it back)

The generic Software Factory triage *establishes* acceptance criteria. Here you
never invent, rewrite, or enrich them: they are frozen in the linked unit spec
and mirrored verbatim into the issue body by the emit script. An issue whose
criteria do not match its unit spec is a defect to escalate, not to fix.

## Label vocabulary (the whole state machine — do not add labels)

| Label | Owner | Meaning |
|---|---|---|
| `sonduit-unit` | emit script | unit issue created from an elaborated unit spec |
| `ready-for-dev` | you, gated (this skill) | the `factory-developer` automation may start one conversation |
| `openhands-review` | developer, on its PR | the reviewer automation may start |
| `needs-human` | any agent | escalation; a human clears it |

## Procedure per triage poll

Consider only issues with `sonduit-unit`, without `ready-for-dev`, without a
linked PR, open. Walk them in ascending number order (the chain is created in
serial order, so the lowest number is the next unit).

1. **Single in-flight invariant (the serialization mechanism).** If any open
   PR exists whose head branch starts with `factory/issue-`, or any open issue
   already carries `ready-for-dev`, then apply nothing this poll and stop.
   The factory runs exactly one unit at a time. This is a process invariant,
   not a preference — parallel development breaks the frozen-contract chain
   (a unit builds on the merged interface of the previous one).
2. **Dependency.** The body's `Depends on: #N` line must reference an issue
   CLOSED with reason *completed* (a `not planned` close does not count). No
   such line means first unit. Unmet → leave unlabeled (a later poll retries);
   comment once only, guarded by the marker `<!-- triage:dep #N -->`.
3. **Spec pointer check.** The body names `Intent spec:` and `Unit spec:`
   paths under `.ai-dlc/`. Read both files in the repo. If a path does not
   exist → `needs-human` + comment.
4. **Criteria fidelity.** Compare the issue's `## Acceptance criteria`
   checklist against the unit spec's `## Completion Criteria`. Missing,
   empty, or materially divergent → `needs-human` + comment quoting both.
   Whitespace/formatting drift is fine; added or dropped criteria are not.
5. **Conflict check.** If the issue body contradicts the unit spec, the
   intent's D-decisions, or `.agent/invariants.md` (the invariants are a
   contract — a conflict is a fact-check against the invariant's WHY), do
   not resolve it. Comment with file:line on both sides and apply
   `needs-human`.
6. If all gates pass: comment one summary line (unit slug, dependency
   satisfied, criteria verified) and apply `ready-for-dev`.

## Rules

- You are the only writer of `ready-for-dev`, and you only ever **add** it.
  Never remove it from an issue: an in-flight unit's issue stays labelled by
  design, and stripping it mid-build orphans the running conversation's
  context. The issue closing on merge is what retires a unit.
- You never edit code, push, open or comment on pull requests, or create
  commit statuses. Queue decisions only.
- D-decisions in `intent.md` and human-approved forks are settled; never
  reopen them and never gate on personal preference about them.
- `.agent/blockers.md` lists deliberately-open defects — never raise them.
- Ambiguity is always an escalation (`needs-human`), never a judgment call.
- One label action per issue per poll; idempotent (re-running must not
  duplicate comments — check for your marker comments first).
