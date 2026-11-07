# Review — PR #29, round 3

Reviewer: sub-agent (agentic-code-review, dedicated worktree, docs-mcp
grounded, read-only). Verdict: **approve-with-nits — "mergeable as-is"**.
All four round-2 fixes verified by probe/teeth-check; fresh-eyes pass
found no regressions. Gates (reviewer worktree): pytest 1095/0, ruff
check/format pass. Orchestrator re-verified every claim.

## Findings and adjudication

| # | Sev/Type | Where | Issue | Verified | Decision |
|---|----------|-------|-------|----------|----------|
| 1 | nit/judgment | `ingress_guard.py` | IPv4-mapped IPv6 allow value canonicalizes to the hex form (`::ffff:172.30.32.2` → `::ffff:ac1e:2002`) — never matches the dotted-quad peer, denies the host **without a log** (unlike the `%`/`002` arms) | Yes — orchestrator probed `str(ipaddress.ip_address("::ffff:172.30.32.2")) == "::ffff:ac1e:2002"` on the pinned interpreter | FIXED (human decision): `resolve_allow_ip` folds `ipv4_mapped` to the v4 form before returning; pin `test_resolve_folds_ipv4_mapped_values` |

The skipped config-surface naming nit (ALLOWLIST single-IP) remains
human-reserved, matching the round-2 adjudication; reviewer explicitly
did not re-report it.

## Gates

Orchestrator post-fix: `1093 passed, 3 skipped`; ruff check/format clean.

## NOT VERIFIED (unchanged)

Supervisor-side behavior (options UI, schema warnings, watchdog,
in-container HEALTHCHECK) is container/human work under the tests-only
device policy.
