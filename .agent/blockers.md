# Blockers — sonduit

Open defects deliberately left unfixed, and known open questions. Reviewers
must not re-report an entry below as new. Builders must not silently "fix"
one — if a build touches a listed defect, say so in the report's DEVIATIONS
section.

Format for new entries (append at the bottom, keep numbers):

```
## B<n> — <one-line title> (<date opened>)
- Status: open
- What/why:
- Where it hurts:
- Disposition (who/which unit addresses it, or "parked until <event>"):
```

## B1 — Ingress port 8099 not restricted to the HA host IP (2026-10-13)
- Status: open
- What/why: The HA app security docs require an ingress app to accept
  connections only from 172.30.32.2 (the HA host as seen from the
  container) and deny all others. The U1 FastAPI shell does not enforce
  source-IP filtering — the unit spec did not call for it, and an
  in-app restriction would break the local dev/curl loop (requests from
  the host or compose network) that the unit's completion criteria
  rely on.
- Where it hurts: Only if the container network is ever exposed beyond
  the Supervisor's isolation; in a normal Supervisor install the app
  network is isolated, and the dev workflow needs the port open.
- Disposition: address in a security pass before store submission (or
  when the first real deploy happens) — e.g. an optional env flag that
  enables the 172.30.32.2 allowlist when running under the Supervisor.
  Do not re-report as new in reviews.
