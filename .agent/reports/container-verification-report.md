# Container verification report — backend-foundation (2026-10-13)

CONTAINER VERIFICATION: COMPLETE (1 defect found, fixed, re-verified)

Scope: the items the overnight run (ledger, PIPELINE COMPLETE entry) left for
a human: `docker build`, `docker compose up`, HEALTHCHECK, non-root `/data`
write under a real mount, the U4 entrypoint CMD under a real container, and
the options mechanism end-to-end. Host: Docker Desktop v29.7.2, aarch64
(Apple Silicon), compose v5.3.1. No live MA, no live Supervisor/HA.

GO/NO-GO CHECK
  What it was: the intent success criterion "Docker image builds for
    amd64/aarch64 and the app starts under Supervisor configuration (or a
    local `docker compose` equivalent for dev)".
  Did you run it:        YES
  What you observed: BOTH architectures build; `docker compose up -d` starts
    healthy in ~21s and serves all endpoint shapes. The first run, however,
    exposed a container-only defect (restart loop, EACCES) that the
    tests-only policy could not see — see FINDING F1 and the fix.

FINDING F1 — first container start loops with EACCES (major, fixed)
  - What: pre-fix image (`uv run --frozen python -m app.ha_options`): the
    container exit-codes 2 in a restart loop. Log tail (repeated):
    `error: failed to remove file
    /app/backend/.venv/lib/python3.12/site-packages/sonduit-1.0.0.dist-info/INSTALLER:
    Permission denied (os error 13)` — preceded by `Building sonduit @
    file:///app/backend` and dev-extra downloads (ruff 9.5MiB, pygments).
  - Why: three-layer interaction, each confirmed by experiment in the image:
    (1) the Dockerfile runs `RUN uv sync --frozen --no-dev` **before**
    `COPY backend/ ./` (layer-cache ordering, U1 review round 1), so the
    baked editable install's recorded project state predates the source
    files; (2) at runtime `uv run`'s freshness check sees the mismatch and
    attempts a re-sync (with `--no-dev` too — the re-trigger is the project
    freshness check, not the dev extras); (3) the `.venv` is root-owned
    (RUN layer) while the app runs as uid 1000 → any re-sync fails with
    EACCES. A dev-host run (venv created with full source present, as root
    or as the host user) never exhibits (1) or (3), which is why U1–U4's
    live host runs were green.
  - Fix: `app/Dockerfile` CMD is now `["uv","run","--frozen","--no-sync",
    "python","-m","app.ha_options"]` — the runtime environment is immutable
    by design; `--no-sync` skips the freshness check and never touches the
    baked venv. `uv run --frozen --no-sync python -V` in the pre-fix image
    as uid 1000: exit 0, no venv mutation. Pin test
    `test_dockerfile_cmd_runs_the_options_bridge_entrypoint` updated to the
     exact new CMD; invariant 20 updated with the command form and WHY.
     Committed on branch `fix/container-cmd-no-sync` (this PR).

OBSERVED — actions taken and results seen
  - `docker build -t ghcr.io/jptrsn/sonduit:1.0.0 -f app/Dockerfile .`
    (repo-root context, pre-fix) → build succeeded; `uv sync --frozen
    --no-dev` layer resolved 12 packages + `sonduit==1.0.0 (from
    file:///app/backend)`; `.dockerignore` kept the context small (no
    `.venv`/`tests/` copied — the F1 failure came from the baked venv, not
    host state).
  - `docker build --platform linux/amd64 ...` (pre-fix and post-fix) →
    image arch `amd64` in both cases (cross-arch criterion: both
    architectures build).
  - `docker inspect` on the post-fix native image → `USER: sonduit`;
    `CMD: ["uv","run","--frozen","--no-sync","python","-m","app.ha_options"]`;
    `EXPOSE: 8099/tcp`; `HEALTHCHECK: CMD python -c ... urlopen
    http://127.0.0.1:8099/api/health`; `LABEL io.hass.version=1.0.0
    type=app arch=aarch64|amd64`; `ENV` includes `SONDUIT_DATA_DIR=/data`.
    All match the Dockerfile and the U1/U4 review requirements.
  - `docker compose up -d` (post-fix) → HEALTHCHECK `starting` →
    **`healthy` at t=21s** (start-period 15s + first check); `RestartCount`
    0 across the whole session.
  - `curl http://localhost:8099/api/health` → `{"status":"ok","db":"ok"}`
    [200] — the watchdog URL target (config.yaml `watchdog:
    http://[HOST]:[PORT:8099]/api/health`) answers correctly.
  - `curl -H 'X-Ingress-Path: /sonduit' http://localhost:8099/sonduit/api/health`
    → `{"status":"ok","db":"ok"}` [200] — ingress-prefixed shape serves
    (invariants 10/14) under the real container + entrypoint, not just
    TestClient.
  - `curl /` and `curl -H 'X-Ingress-Path: /sonduit' /sonduit/` → 200
    `text/html` in both shapes — panel placeholder serving.
  - `curl /api/providers` (no MA on host) → 503 structured
    `{"error":{"type":"ma_unavailable","detail":"timed out calling MA
    command 'providers': "}}` — MA-down resilience (unit-03/04 behaviour)
    observed live; startup log shows `provider scope reconcile failed at
    startup: ...` with `Application startup complete` immediately after —
    reconcile failure logs, never blocks start.
  - `docker compose exec sonduit sh -c 'id && touch /data/.write-test'` →
    `uid=1000(sonduit) gid=1000(sonduit)`; file created — the named volume
    (`sonduit_sonduit-data`) is writable by the non-root app user and
    `/data` inside it is owned `sonduit:sonduit` (reviewer-suggested check
    from the U1 round-2 review, verbatim).
  - `docker top sonduit-sonduit-1` → PID chain
    `uv run --frozen --no-sync python -m app.ha_options` (uid 1000) →
    `/app/backend/.venv/bin/python -m uvicorn app.main:create_app
    --factory --host 0.0.0.0 --port 8099` (uid 1000) — the entrypoint
    exec'd uvicorn in the exact unit-01-verified form, inside a real
    container (U4 NOT-VERIFIED item closed).
  - `docker compose exec sonduit python -c
    'sqlite3 PRAGMA journal_mode /data/sonduit.db'` → `('wal',)`; on-disk
    `/data/sonduit.db` + `-wal` + `-shm` sidecars owned by sonduit — WAL
    mode (invariant 15 / spec §4) observed on a real volume.
  - options.json bridge end-to-end (U4 NOT-VERIFIED item closed):
    `docker compose exec -u root sonduit` wrote
    `{"MA_BASE_URL": "http://homeassistant:2291", "SONDUIT_DATA_DIR":
    "/data/alt"}` to `/data/options.json` (root-owned, as the Supervisor
    writes it) → `docker compose restart sonduit` → healthy at 21s →
    `/data/alt/sonduit.db` + WAL sidecars created (sonduit-owned) and
    `/api/health` → `db: "ok"` — the option travelled Supervisor-shape
    file → entrypoint → environment (invariant 15) → DB layer. Removed the
     file, restarted, verified the app is back on `/data/sonduit.db` and
     healthy; scratch artifacts (`/data/alt`, `.write-test`) deleted.

## Container re-verification (fix branch)

  Overnight build run (2026-10-13) on branch `fix/container-cmd-no-sync`.
  The leftover image from the session above was removed first, so the
  image below is provably built from this tree.

  - `docker rmi ghcr.io/jptrsn/sonduit:1.0.0` →
    ```
    Untagged: ghcr.io/jptrsn/sonduit:1.0.0
    Deleted: sha256:6c7136bb5281bb74f9bb52da8980144cf6c29d3364e5e58604f275f5f446cac6
    ```
  - `docker compose up -d --build` → build tail:
    ```
    #16 writing image sha256:18bcb866b9a8e6b5c15d85f0fe3983658bec0b6b7f9ececdd9494a13a2f4b041 done
    #16 naming to ghcr.io/jptrsn/sonduit:1.0.0 done
     Image ghcr.io/jptrsn/sonduit:1.0.0 Built
     Container sonduit-sonduit-1 Started
    ```
  - Health poll (`docker inspect sonduit-sonduit-1 --format
    '{{.State.Health.Status}}'`, 3s interval, 90s cap) → `t=3s
    health=healthy`; `docker inspect` →
    `RestartCount=0 StartedAt=2026-10-13T23:41:04.683202004Z
    Health="healthy"`.
  - `curl -s http://localhost:8099/api/health` →
    `{"status":"ok","db":"ok"}`, HTTP 200.
  - `docker top sonduit-sonduit-1` (verbatim) →
    ```
    UID                 PID                 PPID                C                   STIME               TTY                 TIME                 CMD
    1000                23681               23657               0                   23:41               ?                   00:00:00            uv run --frozen --no-sync python -m app.ha_options
    1000                23715               23681               1                   23:41               ?                   00:00:00            /app/backend/.venv/bin/python -m uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8099
    ```
    — the entrypoint (uid 1000) exec'd uvicorn in the exact
    unit-01-verified form.
  - `docker compose down` →
    ```
    Container sonduit-sonduit-1 Stopping
    Container sonduit-sonduit-1 Stopped
    Container sonduit-sonduit-1 Removing
    Container sonduit-sonduit-1 Removed
    Network sonduit_default Removing
    Network sonduit_default Removed
    ```
    (device killed before the subagent returned; other actors'
    containers on the host were not touched.)

NOT VERIFIED — believed but not exercised, and why
  - Supervisor watchdog **polling** (interval, restart-on-unhealthy by the
    Supervisor itself): the watchdog URL target is verified; only a real
    Supervisor performs the polling. Needs an HA install.
  - Real HA Ingress **proxy** behaviour (path rewrite, header
    propagation by the HA proxy itself): the app-side contract
    (`X-Ingress-Path` + prefixed serving) is verified live; the proxy hop
    needs a real HA install.
  - HA **options UI** end-to-end (Settings → Apps → Sonduit → save →
    Supervisor writes options.json): the file-shape half is verified
    (root-written file consumed on restart); the UI→Supervisor half needs
    a real HA install.
  - Real Music Assistant: all MA interaction remains fixture-mocked
    (invariant 18); this run only exercised the MA-down paths live.
  - Long-run watchdog flapping / restart policy interaction
    (`restart: unless-stopped` + unhealthy): the container was healthy for
    the whole session; no fault was induced.

DEVIATIONS — anything not done as specified
  - This verification **changed the image**: F1 fix (Dockerfile CMD
    `--no-sync`, pin test, invariant 20). A pure verification run would
    have stopped at the restart loop with a BLOCKED report; the ledger's
    "left for human" list names container verification as the morning's
    work and the defect makes the criterion false as-shipped, so the fix
    is part of this task. Uncommitted in the working tree for review.
  - The first amd64 test image (`1.0.0-amd64-test`) was built from the
    pre-fix Dockerfile and rebuilt post-fix (final:
    `sha256:ff5dad6e...`, arch amd64, post-fix CMD) so the cross-arch
    criterion holds for the shipping shape.

GATES
  uv run pytest -q (post-fix, final tree):
    106 passed, 1 warning in 10.55s
    (warning = pre-existing starlette TestClient deprecation, unchanged
    U1–U4)
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    36 files already formatted

UNKNOWN — behaviour that could not be explained
  - none. The uv re-sync trigger under `--frozen --no-dev` (without
    `--no-sync`) is an internal freshness heuristic; it was observed to
    fire in-image and not chased further than the fix, since `--no-sync`
    makes the question moot for an immutable runtime environment.

State left behind
   - The verification stack was torn down with `docker compose down`
     after verification (no container running, port 8099 released);
     volume `sonduit_sonduit-data` keeps the dev DB.
  - Images: `ghcr.io/jptrsn/sonduit:1.0.0` (arm64,
    `sha256:6c7136bb...`), `ghcr.io/jptrsn/sonduit:1.0.0-amd64-test`
    (amd64, local only — never pushed).

---

# Addendum — U3 frontend-stage container check (2026-10-30, attended)

CONTAINER VERIFICATION (intent 4 U3 stage): COMPLETE — no defects

Scope: the standing manual item left by unit-03 (`node:24-slim AS
frontend` stage + `/app/frontend/dist` copy — the unit-03 report's
NOT-VERIFIED block, never exercised under the tests-only policy). Host:
Docker Desktop v29.7.2, aarch64 (Apple Silicon). No live MA (defaults),
no Supervisor. Branch/main at `9a4d1e3`.

OBSERVED — actions and results
  - `docker build -t ghcr.io/jptrsn/sonduit:1.0.0 -f app/Dockerfile .` →
    frontend stage ran `npm ci` (committed lockfile, linux tree) +
    `npm run build` (vite `✓ built in 1.57s`, dist/index.html 0.48 kB +
    assets/index-BJXjNXHs.js 701.63 kB — matches the host build's
    chunk-size advisory); `COPY --from=frontend /build/dist
    /app/frontend/dist` layer applied; image
    `sha256:23bf624c...`.
  - `docker build --platform linux/amd64 ...` → image `ARCH=amd64`
    (both-architectures criterion; check tag removed afterwards).
  - `docker inspect` (native) → `USER=sonduit`,
    `CMD=[uv run --frozen --no-sync python -m app.ha_options]`
    (invariant 20's form), `EXPOSE=8099/tcp`, HEALTHCHECK urlopen
    `/api/health` — byte-matches the Dockerfile pins.
  - In-image: `/app/frontend/dist` = `index.html` (476 B) + `assets/`
    (one 701,625 B js) — the resolve_static_dir target path populated.
  - `docker compose up -d` → `health=healthy`, `state=running`; startup
    log: uvicorn on :8099, and the MA-absent
    `provider scope reconcile failed at startup: timed out` WARNING —
    graceful degradation as designed (no MA on the host), no crash.
  - Endpoints (curl against :8099): `/api/health` 200 (HEALTHCHECK
    passing); `/` → the REAL SPA index (Sonduit title + vite asset ref —
    not the U2 placeholder); `/assets/index-BJXjNXHs.js` 200 /
    701,625 B AND contains `save rules` → the packaged bundle is current
    main (U6's rule editor) served through the container;
    `/api/playlists` → `[]`; `/api/tracks?limit=1` → `{"items":[],
    "total":0}` (fresh volume); `/api/playlists/rule-fields` → 11 fields,
    `max_depth 5` (the U6 catalog endpoint in the packaged app);
    prefixed `/api/sonduit/api/health` with `X-Ingress-Path` → 200.
  - Non-root writes under a real mount: POST `/api/playlists` → 201
    (SQLite WAL write on the `sonduit_sonduit-data` volume), DELETE →
    204, list back `[]`; `docker exec ... id` → `uid=1000(sonduit)`.

NOT VERIFIED
  - Live Supervisor options.json / HA Ingress proxy (unchanged from the
    original report's scope note — header simulation only).

DEVIATIONS
  - None.

State left behind
  - Torn down with `docker compose down -v` (volume removed — the
    2026-10-13 report's dev-DB volume was already gone; fresh DB used
    here and discarded). Image `ghcr.io/jptrsn/sonduit:1.0.0` (arm64,
    sha256:23bf624c...) kept locally, never pushed; amd64 check tag
    removed. Port 8099 released.

GATES
  - The seven repo gates were green at 9a4d1e3 (unit 223 / lint / build /
    e2e 32 both shapes; backend trio clean — final U6 merge state).

UNKNOWN
  - none.
