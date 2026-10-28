import { expect, test } from '@playwright/test'

// The SPA's live invariant-14 proof: the panel must load, route and talk to
// the API identically at the bare path and under the X-Ingress-Path prefix
// (the API-level proof lives in backend tests/test_ingress_path.py). The
// prefixed shape also observes D1's `base: './'` in its positive direction:
// the built index.html's ./assets/… references resolve against the document
// URL through the prefix-stripping middleware. (With `base: '/'` the
// browser would request /assets/… at the *host* root — which the HA proxy
// never routes to the app, so the panel would not load in production; that
// proxy-boundary half is not observable in this direct-addressed harness,
// where the app serves the bare path by invariant 14. The local guard
// against a base flip is the exported-config pin in vite-config.test.ts.)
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

const SECTION_LABELS = ['Library', 'Providers', 'Smart Playlists', 'Static Playlists']

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name}`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('panel loads, drawer has the four sections, Providers lists the mock MA, Library placeholder shows', async ({
      page,
    }) => {
      await page.goto(shape.path)
      await expect(page).toHaveTitle('Sonduit')
      // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder at
      // backend/app/static shares <title>Sonduit</title>, so the title
      // alone cannot prove the SPA is being served — a missing dist passed
      // line above and failed everything after it on the U3 CI maiden
      // flight. The placeholder text must never be present.
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      // D3 drawer: all four sections.
      const nav = page.getByRole('navigation', { name: 'Sonduit sections' })
      for (const label of SECTION_LABELS) {
        await expect(nav.getByRole('link', { name: label })).toBeVisible()
      }

      // Central pane: the Library placeholder; AppBar titles the view.
      await expect(page.getByText(/Library placeholder/)).toBeVisible()
      await expect(page.getByRole('banner').getByRole('heading', { name: 'Library' })).toBeVisible()
      expect(page.url()).toContain('#/library')

      // Providers section lists the mock MA's music providers (fixture
      // data: Local Files + Spotify active, Tidal inactive).
      await nav.getByRole('link', { name: 'Providers' }).click()
      await expect(page.getByRole('heading', { name: 'Providers' })).toBeVisible()
      const list = page.getByRole('list', { name: 'music providers' })
      await expect(list).toBeVisible()
      await expect(list.getByText('Local Files', { exact: true })).toBeVisible()
      await expect(list.getByText('Spotify', { exact: true })).toBeVisible()
      const tidal = list.getByRole('listitem').filter({ hasText: 'Tidal' })
      await expect(tidal).toContainText('inactive')
      await expect(tidal.getByRole('button')).toHaveAttribute('aria-disabled', 'true')
    })
  })
}
