import { expect, test } from '@playwright/test'

// App-distribution U04: the Status page's warning state on the real stack, in
// both ingress shapes.
//
// The warning arm is the DEFAULT harness state: scripts/start-e2e.mjs boots the
// app with MA_ACCESS_TOKEN: '' (line ~80), so GET /api/ma/status answers
// token_source "none" and the frozen Alert must render — no seeding, no stubbing
// (the connect arm has no state to reach here; its rendering is pinned in
// StatusView.test.tsx, and the backend arms in tests/test_ma_status_api.py).
//
// The two shapes are the SPA-level invariant-14 proof for this call: at the bare
// path the page must request /api/ma/status, under the prefix /api/sonduit/api/
// ma/status (the X-Ingress-Path header makes the backend strip it). Harness
// sanity per AGENTS.md's two-claim rule: the request assertion proves the call
// the render depends on actually happened at the expected path, and the
// placeholder check proves the SPA — not the U2 static placeholder — is served.
//
// The base_url row pins the harness values (MA_BASE_URL at the mock MA, whose
// stream derivation is port+2 — invariant 18), so a status page silently reading
// a stale or fabricated config cannot pass.

interface Shape {
  name: string
  path: string
  extraHTTPHeaders?: Record<string, string>
}

const SHAPES: Shape[] = [
  { name: 'bare', path: '/' },
  {
    name: 'prefixed',
    path: '/api/sonduit/',
    extraHTTPHeaders: { 'X-Ingress-Path': '/api/sonduit' },
  },
]

// start-e2e.mjs's harness values (the mock MA's port; stream = port + 2).
const MOCK_MA_PORT = 12291
const STATUS_PATHNAME = (shape: Shape): string => `${shape.path}api/ma/status`

for (const shape of SHAPES) {
  test.describe(`MA status — ingress shape: ${shape.name}`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('drawer Status item opens the page; the no-token Alert renders and links the docs', async ({
      page,
    }) => {
      const statusRequests: string[] = []
      page.on('request', (request) => {
        const pathname = new URL(request.url()).pathname
        if (pathname.endsWith('/api/ma/status')) statusRequests.push(pathname)
      })

      await page.goto(shape.path)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      // Drawer: "Status" joins the Library/Listening-stats family. (Desktop
      // Chrome → the permanent drawer; the temporary drawer renders the same
      // SECTIONS list, pinned in App.test.tsx and exercised below by the click.)
      const nav = page.getByRole('navigation', { name: 'Sonduit sections' })
      await expect(nav.getByRole('link', { name: 'Status' })).toBeVisible()
      await nav.getByRole('link', { name: 'Status' }).click()
      await expect(page).toHaveURL(/#\/status$/)
      await expect(
        page.getByRole('banner').getByRole('heading', { name: 'Status' }),
      ).toBeVisible()

      // The card loaded against the real route (no MA running anywhere).
      await expect(page.getByTestId('ma-status-card')).toBeVisible()
      expect(statusRequests).toEqual([STATUS_PATHNAME(shape)])

      // The frozen warning copy + docs link — this unit's completion criterion.
      const alert = page.getByTestId('ma-not-connected-alert')
      await expect(alert).toBeVisible()
      await expect(alert).toContainText(
        'Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings → Profile → Long-lived access token)',
      )
      const docsLink = page.getByTestId('ma-auth-docs-link')
      await expect(docsLink).toHaveText('docs/ma-auth.md')
      await expect(docsLink).toHaveAttribute('href', /docs\/ma-auth\.md$/)

      // The honest state rows, pinned to the harness config.
      await expect(page.getByTestId('status-value-token')).toHaveText('not set (none)')
      await expect(page.getByTestId('status-value-base-url')).toHaveText(
        `http://127.0.0.1:${MOCK_MA_PORT}`,
      )
      await expect(page.getByTestId('status-value-stream-base-url')).toHaveText(
        `http://127.0.0.1:${MOCK_MA_PORT + 2}`,
      )
    })
  })
}
