# Review — PR #29, round 2

Reviewer: sub-agent (agentic-code-review, dedicated worktree, docs-mcp
grounded, read-only). Verdict: **approve-with-nits**. Round-1 fixes: 4
fixed, 1 partially-fixed. Orchestrator verified every claim against the
code before adjudicating.

## Findings and adjudication

| # | Sev/Type | Where | Issue | Verified | Decision |
|---|----------|-------|-------|----------|----------|
| 1 | minor/fact | `.ai-dlc/backlog.md:112` | Stale `_MAX_SQLITE_INT` name survived fix-5's rename | Yes | FIXED: renamed to `MAX_SQLITE_INT` |
| 2 | minor/fact | `tests/test_app_packaging.py` | options↔schema 1:1 unpinned — round-1's Supervisor-break class could recur on the next option | Yes (no coverage existed) | FIXED: `test_every_option_has_a_schema_entry`; **red-verified** — deleting the schema line fails it, restoring passes |
| 3 | minor/judgment | `ingress_guard.py` | Scoped IPv6 allow value (`fe80::1%eth0`) validates but can never match a bare peer — same silent-denial class as round-1 #3 | Yes (probe reproduced) | FIXED: `%` in value → gate OFF + `logger.error` (unusable value is never a partial gate); pin `test_resolve_rejects_scoped_ipv6` |
| 4 | minor/fact | `test_subsonic_catalog.py` | Truncation convention unpinned: `round()` survives the suite (10.5→10 and 212.4→212 agree with `int()`; only `nine`=201.9 distinguishes, asserted DB-side only) | Yes — real mutation gap | FIXED: `getSong(nine) == 201` wire pin |
| 5 | nit/judgment | `app/config.yaml:46` | `..._ALLOWLIST` name promises a list; gate implements a single IP | Fair | SKIPPED (human call) — renaming is a config-surface change; parked with the submission-time operator duties |

Gates (reviewer worktree): pytest 1093 passed; ruff clean. Orchestrator
post-fix: `1092 passed, 3 skipped` (the +2 new tests; reviewer's 1093
baseline counted the 3 SPA skips differently in its worktree), ruff
check/format clean.

## NOT VERIFIED

- Supervisor-side behavior remains container/human work (tests-only
  device policy); the schema fix stands on the indexed home-assistant-apps
  docs plus the new packaging pin.
