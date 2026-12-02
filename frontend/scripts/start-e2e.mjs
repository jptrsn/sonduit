#!/usr/bin/env node
// e2e stack launcher (intent 4 D10): spawns from backend/ the mock MA
// (:12291) and the real uvicorn app (:18099) with env per the unit spec —
// MA_BASE_URL at the mock, empty MA token, gitignored temp data dir (wiped
// on start), and the HA env vars scrubbed to empty (HAConfig.enabled =
// False → no listener, backend/app/ha/config.py). Polls /api/health (30 s
// budget), then stays alive until the Playwright webServer kills us;
// tears both processes down on exit.
import { spawn, spawnSync } from 'node:child_process'
import { mkdirSync, rmSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const backendDir = path.join(frontendDir, '..', 'backend')
const dataDir = path.join(frontendDir, '.e2e-data')

const MOCK_MA_PORT = 12291
const APP_PORT = 18099
const HEALTH_URL = `http://127.0.0.1:${APP_PORT}/api/health`
const HEALTH_BUDGET_MS = 30_000

const children = []
let shuttingDown = false

function shutdown(code = 0) {
  if (shuttingDown) return
  shuttingDown = true
  for (const child of children) {
    if (child.exitCode === null && child.signalCode === null) {
      child.kill('SIGTERM')
    }
  }
  process.exit(code)
}

process.on('SIGINT', () => shutdown())
process.on('SIGTERM', () => shutdown())

function start(name, args, env = {}) {
  const child = spawn('uv', args, {
    cwd: backendDir,
    env: { ...process.env, ...env },
    stdio: ['ignore', 'inherit', 'inherit'],
  })
  child.on('error', (err) => {
    console.error(`[start-e2e] failed to spawn ${name}: ${err.message}`)
    shutdown(1)
  })
  child.on('exit', (code, signal) => {
    if (shuttingDown) return
    console.error(`[start-e2e] ${name} exited (code ${code}, signal ${signal})`)
    shutdown(1)
  })
  children.push(child)
  return child
}

// Build first, always: uvicorn serves frontend/dist, and the U2 placeholder
// at backend/app/static shares <title>Sonduit</title> — a missing/stale dist
// still passes the spec's title assertion and misattributes every later
// failure (seen on the U3 CI maiden flight: 2 failed, "element(s) not
// found", because the job checked out without dist). Building here keeps the
// harness correct in any tree and the served bundle current with it.
const build = spawnSync('npm', ['run', 'build'], {
  cwd: frontendDir,
  stdio: 'inherit',
})
if (build.status !== 0) {
  console.error(`[start-e2e] npm run build failed (status ${build.status})`)
  process.exit(build.status ?? 1)
}

rmSync(dataDir, { recursive: true, force: true })
mkdirSync(dataDir, { recursive: true })

start('mock-ma', ['run', 'python', '-m', 'tests.mock_ma_server', '--port', String(MOCK_MA_PORT)])
start('sonduit', ['run', 'uvicorn', 'app.main:create_app', '--factory', '--host', '127.0.0.1', '--port', String(APP_PORT)], {
  MA_BASE_URL: `http://127.0.0.1:${MOCK_MA_PORT}`,
  MA_ACCESS_TOKEN: '',
  SONDUIT_DATA_DIR: dataDir,
  SUPERVISOR_TOKEN: '',
  HA_ACCESS_TOKEN: '',
  HA_WS_URL: '',
  HA_BASE_URL: '',
  // Intent 9 U5 (stats.spec.ts seeding prerequisite): the harness carries a
  // SUBSONIC_* env so the PRODUCTION bootstrapper
  // (app/main.py::_bootstrap_subsonic_credentials) writes the sync
  // credential row for `default` at startup — no backend code change and no
  // dev/e2e-only seeding route (invariant 36 keeps exactly three
  // playback_history writers). The upsert is keyed on username, so a
  // reuse-server restart just re-writes the same row. The values are
  // harness-local fixture secrets, like every other env here.
  SUBSONIC_USERNAME: 'e2e-stats',
  SUBSONIC_PASSWORD: 'e2e-stats-password',
  // >= 32 chars (the bootstrapper's admission rule); the stats spec seeds
  // via Basic auth, so this key only needs to be valid, not used.
  SUBSONIC_API_KEYS: 'e2e-stats-api-key-0123456789abcdef',
})

const deadline = Date.now() + HEALTH_BUDGET_MS
let ready = false
while (!ready && Date.now() < deadline) {
  try {
    const response = await fetch(HEALTH_URL, { signal: AbortSignal.timeout(2000) })
    const body = await response.json().catch(() => null)
    ready = response.ok && body?.status === 'ok' && body?.db === 'ok'
  } catch {
    // not listening yet
  }
  if (!ready) await new Promise((resolve) => setTimeout(resolve, 250))
}
if (!ready) {
  console.error(`[start-e2e] app not healthy at ${HEALTH_URL} within ${HEALTH_BUDGET_MS} ms`)
  shutdown(1)
}

// stay alive until the harness kills us (Playwright webServer)
setInterval(() => {}, 1 << 30)
