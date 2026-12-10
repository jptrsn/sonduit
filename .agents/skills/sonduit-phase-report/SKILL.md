---
name: sonduit-phase-report
description: The sonduit verification protocol and phase-report template. Use when writing or appending a unit phase report in .agent/reports/, recording gate evidence, or reviewing a report's evidence quality.
triggers:
  - phase report
  - verification report
---

# Sonduit phase report (verification protocol)

Canonical source: `.agent/verification-protocol.md`. This skill is the
operative copy for agents that cannot open that file first; the two must not
drift — if they differ, `.agent/verification-protocol.md` wins.

Location: `.agent/reports/unit-NN-<slug>-report.md` — one file per unit;
defect-lane builds use `.agent/reports/qa-<issue-number>-report.md` instead
(same template, same mandatory section order; the "unit" is the issue).
Unit build steps add `## Step <k>` sections; review rounds append below. Every
field is mandatory; write "none" where it applies. Do not summarise the
structure away.

## Evidence rules (the point of the whole document)

- An **OBSERVED** entry names an action *you took* and a result *you saw*.
  "pytest passed" is not an OBSERVED entry. "`test_stream_url` asserted the
  token was exchanged and the returned URL carried the stream id" is.
- Anything you believe works but did not exercise goes in **NOT VERIFIED**,
  with the reason. A long NOT VERIFIED section is fine and honest; an empty
  one after only running the gate suite is not.
- Container verification (docker build / `docker compose up`) and live
  HA/MA smoke are manual (human) work in this repo (tests-only device
  policy, 2026-10-12) → NOT VERIFIED with that note. Not BLOCKED — unless
  that criterion is the point of the task; then the unit is BLOCKED, said
  plainly.
- A failing test is a finding: report it; adjusting a test to match the code
  is a DEVIATION and must be declared.
- A negative result is a claim about two things (the feature and the
  harness): before concluding absence, show the harness can see a
  known-present thing.

## Template

```
UNIT <NN> (<slug>): COMPLETE | BLOCKED

GO/NO-GO CHECK
  What it was:
  Did you run it:        YES | NO
  What you observed:
  (If NO and the criterion is the point of the task, status above must be BLOCKED.)

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - <action you took> → <what you saw happen>

NOT VERIFIED — implemented but not exercised, and why
  -

DEVIATIONS — anything not done as the unit specified
  -

GATES
  <each applicable gate command>: <verbatim tail of the run>
  (a new file with warnings cannot be called "pre-existing")

UNKNOWN — behaviour you could not explain
  -

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  -

BLOCKERS — anything raised in .agent/blockers.md or escalated
  -
```

Review rounds append:

```
## Review round <r>
- FINDING <id>: fixed (commit SHA) | rebutted (evidence)
- GATES re-run tails:
- OBSERVED additions (if behaviour changed):
```

## For reviewers reading a report

A report whose OBSERVED entries are gate-suite paraphrases ("all tests
pass", "verified behaviour works") is a **blocker-class finding**: the unit
has no behaviour evidence. A GO/NO-GO CHECK whose criteria have no
corresponding OBSERVED entry is likewise blocker-class. Cite the rule and
the offending line.
