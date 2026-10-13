# Verification protocol — sonduit

What counts as evidence, and the required report format.

## Evidence rules

- **OBSERVED** entries must name an action *you took* and a result *you saw*.
  For a backend service, the actions are tests you ran (name the test, or the
  endpoint exercised via `TestClient`/mocked MA) and the output you saw.
  "pytest passed" is not an OBSERVED entry. "`test_stream_url` asserted the
  token was exchanged and the returned URL carried the stream id" is.
- Anything you believe works but did not exercise goes in **NOT VERIFIED**.
  That section being long is fine and honest. It being empty when you only
  ran the gate suite is not.
- **Container verification (docker build / `docker compose up`) is manual
  (human) work in this repo and is excluded from unattended runs** (tests-only
  device policy, 2026-10-12). Criteria that require it belong in NOT VERIFIED
  with that note — they are not BLOCKED, unless that criterion is the point of
  the task.
- **A failing test is a finding.** Report it. Do not adjust the test to match
  the code without saying so in DEVIATIONS.
- **A negative result is a claim about the feature and the harness.** Before
  concluding absence, confirm the harness can see a known-present thing.

## Required report format

Location: `.agent/reports/unit-NN-<slug>-report.md`
(once per unit; review rounds append to the same file).

Copy this structure. Do not summarise it away. Every field is mandatory;
write "none" where it applies.

```
UNIT <NN> (<slug>): COMPLETE | BLOCKED

GO/NO-GO CHECK
  What it was:
  Did you run it:        YES | NO
  What you observed:
  (If NO and the criterion is the point of the task, status above must be BLOCKED.)

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA)
  - <action you took> → <what you saw happen>

NOT VERIFIED — implemented but not exercised, and why
  -

DEVIATIONS — anything not done as the unit specified
  -

GATES
  uv run pytest -q:
  uv run ruff check .:
  uv run ruff format --check .:
  (verbatim tails; a new file with warnings cannot be called "pre-existing")

UNKNOWN — behaviour you could not explain
  -
```

Review rounds (appended below the initial report):

```
## Review round <r>
- FINDING <id>: fixed (commit SHA) | rebutted (evidence)
- GATES re-run tails:
- OBSERVED additions (if behaviour changed):
```
