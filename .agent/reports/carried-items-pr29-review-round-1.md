# Review — PR #29 (chore/carried-items-2026-11-04), round 1

Reviewer: one sub-agent (agentic-code-review skill, dedicated worktree,
docs-mcp grounded, read-only). Verdict returned: **request-changes**.
Every finding independently verified by the orchestrator against the code
before adjudication (verification-protocol: sub-agent reports are claims).

## Findings and adjudication

| # | Sev/Type | Where | Issue | Verified? | Decision |
|---|----------|-------|-------|-----------|----------|
| 1 | major/fact | `app/config.yaml:47-53` | `SONDUIT_INGRESS_ALLOWLIST` in `options` but absent from `schema` — Supervisor cannot set it through the supported flow; breaks the B1 operator duty | Yes — all six sibling options have schema entries | FIXED: `SONDUIT_INGRESS_ALLOWLIST: str` added to `schema` |
| 2 | major/fact | `backend/app/playback/plan.py:99` | Pre-existing adjacent: raw `row.get("duration")` + frozen `PlanItem.duration: int \| None` → REAL (MA-float) member ValidationError→500 on every plan endpoint | Yes — reviewer gate-verified `PlanItem(duration=10.5)` raises; pins use int durations | FIXED (human decision — same class as the (c) adjudication): ONE `int()` at the `_item_from_row` projection (`_plan_duration`); `track` row stays verbatim (frozen D6). Pins: DB faithful 61.5, wire 61 int, `PlanItem(**item)` accepted |
| 3 | minor/fact | `backend/app/ingress_guard.py` | Allow value string-compared, never IP-validated: `172.30.32.002` / uppercase IPv6 silently deny the real host (fail-closed, healthcheck still 200 — misleading) | Yes — reproduced `peer_allowed("172.30.32.2", "172.30.32.002") is False` | FIXED: `resolve_allow_ip` validates + canonicalizes via `ipaddress`; unparseable → gate OFF + `logger.error` (never a startup crash, never a partial gate); `peer_allowed` compares `str(address)` |
| 4 | nit/fact | `tests/test_subsonic_catalog.py` | `_int_param` missing the inclusive-ceiling accept arm (2⁶³−1 must parse) that `parse_song_id` has | Yes | FIXED: one-line accept pin added |
| 5 | nit/judgment | `ids.py` + importers | `_MAX_SQLITE_INT` private name used as cross-module contract | Yes | FIXED (human said fix all): renamed `MAX_SQLITE_INT`, exported in `__all__` |

Gate results (reviewer, dedicated worktree): pytest pass (1090/0 — the
three SPA-conditional skips don't fire there), ruff check pass, ruff
format pass. Orchestrator final gates: `1090 passed, 3 skipped`, ruff
check/format clean.

## NOT VERIFIED

- The Supervisor behavior itself (options UI, schema validation warnings)
  is container/human work by the tests-only device policy — finding 1's
  fix rests on the indexed `home-assistant-apps` docs the reviewer quoted
  ("schema ... describes how we should validate the user input"), not on
  a live Supervisor observation.
