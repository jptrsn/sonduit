import { defineConfig, devices } from '@playwright/test'

// D10: e2e against the *real* stack — uvicorn (temp DB, HA scrubbed) plus
// the standalone mock MA server, both started by scripts/start-e2e.mjs.
export default defineConfig({
  testDir: './e2e',
  // Artifacts go under the gitignored .e2e-data/ (wiped by the launcher).
  outputDir: './.e2e-data/test-results',
  use: {
    baseURL: 'http://127.0.0.1:18099',
  },
  // The harness runs ONE uvicorn + mock MA (webServer) whose SQLite file is
  // shared by every spec: unit-04's scope-toggle spec writes provider_config,
  // so parallel workers would race provider scope against the search/browse
  // specs. One worker keeps the suite deterministic (the whole e2e suite is
  // seconds).
  workers: 1,
  // chromium only (the unit spec's gate definition). `channel: 'chromium'`
  // runs headless on the full chromium build (new headless mode) rather
  // than the separate chromium-headless-shell artifact — one browser
  // artifact for `playwright install chromium` on the dev host and in CI.
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], channel: 'chromium' },
    },
  ],
  webServer: {
    command: 'node scripts/start-e2e.mjs',
    url: 'http://127.0.0.1:18099/api/health',
    timeout: 60_000,
    reuseExistingServer: !process.env.CI,
  },
})
