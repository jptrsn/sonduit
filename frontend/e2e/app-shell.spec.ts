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

// Unit-05 step 3: the drawer's Smart/Static LINK sections are replaced by
// the PlaylistsDrawer (headings + per-section "New" affordances; smart's is
// the unit-06 placeholder). The nav keeps only the Library link.

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name}`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('panel loads, drawer has the sections + Providers tree, Library view shows', async ({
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

      // D3 drawer: the Library link; no dead /playlists/* links remain.
      const nav = page.getByRole('navigation', { name: 'Sonduit sections' })
      await expect(nav.getByRole('link', { name: 'Library' })).toBeVisible()
      await expect(nav.getByRole('link', { name: 'Smart Playlists' })).toHaveCount(0)
      await expect(nav.getByRole('link', { name: 'Static Playlists' })).toHaveCount(0)

      // D3 (unit-05 step 3): the playlist sections are the PlaylistsDrawer
      // — Static/Smart headings + the two "New" affordances (unit-06 step 3
      // replaced smart's disabled placeholder — it now opens the rule
      // editor; the journey itself is smart.spec.ts).
      const playlists = page.getByRole('region', { name: 'Playlists' })
      await expect(playlists.getByRole('heading', { name: 'Static Playlists' })).toBeVisible()
      await expect(playlists.getByRole('heading', { name: 'Smart Playlists' })).toBeVisible()
      await expect(playlists.getByRole('button', { name: 'new static playlist' })).toBeVisible()
      await expect(playlists.getByRole('button', { name: 'new smart playlist' })).toBeEnabled()

      // Central pane: the live Library view (unit-05 step 2 retired the
      // placeholder) — "N of M" header + the dedicated library search
      // field; totals are NOT pinned here (the shared harness DB is seeded
      // by other specs). AppBar titles the view.
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
      await expect(page.getByRole('textbox', { name: 'library search' })).toBeVisible()
      await expect(page.getByRole('banner').getByRole('heading', { name: 'Library' })).toBeVisible()
      expect(page.url()).toContain('#/library')

      // D3 (unit-04): the drawer's Providers section IS the tree — it lists
      // the mock MA's music providers (fixture data: Local Files + Spotify
      // active, Tidal inactive → no expand control).
      const tree = page.getByRole('region', { name: 'Providers' })
      await expect(tree.getByText('Local Files')).toBeVisible()
      await expect(tree.getByText('Spotify')).toBeVisible()
      await expect(tree.getByText('Tidal')).toBeVisible()
      await expect(tree.getByRole('button', { name: 'expand Local Files' })).toBeVisible()
      await expect(tree.getByRole('button', { name: 'expand Tidal' })).toHaveCount(0)
    })
  })
}
