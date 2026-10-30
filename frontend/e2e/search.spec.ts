import { expect, test } from '@playwright/test'

// Unit-04 e2e (criterion 12, US-02): the real app-bar provider search —
// ≥2 chars + 300 ms debounce → GET /api/search, the results table over the
// mock MA's combined search results, the <2-char hint, and clearing the
// field returning to the previous view. Mirrors app-shell.spec's two-shape
// pattern (bare + Ingress prefix).
//
// Search spans the in-scope providers, so Spotify must be in scope.
// workers: 1 + browse.spec's restore step keep the shared DB clean, but the
// spec still re-enables Spotify defensively at start rather than depend on
// another file's bookkeeping.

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

const SPOTIFY = 'spotify--s'

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — search`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('app-bar search: "Daft" → results; "D" → hint; clear → previous view', async ({
      page,
    }) => {
      await page.goto(shape.path)
      await expect(page).toHaveTitle('Sonduit')
      // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder at
      // backend/app/static shares <title>Sonduit</title> — the placeholder
      // text must never be present.
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      // Defensive scope guard: wait for the tree, then guarantee Spotify is
      // in scope (the mock's Daft Punk/Get Lucky rows are spotify--s).
      const tree = page.getByRole('region', { name: 'Providers' })
      await expect(tree.getByRole('button', { name: 'expand Local Files' })).toBeVisible()
      const scopeSpotify = page.getByRole('switch', { name: 'scope Spotify' })
      if (!(await scopeSpotify.isChecked())) {
        const put = page.waitForResponse(
          (response) =>
            response.url().includes(`/providers/${SPOTIFY}/config`) && response.status() === 200,
        )
        await scopeSpotify.click()
        await put
        await page.reload()
        await expect(scopeSpotify).toBeChecked()
      }

      const searchField = page.getByRole('textbox', { name: 'search', exact: true })
      const rows = page.getByRole('row')

      await searchField.fill('Daft')

      // The mock's combined SEARCH fixture (artists/albums/tracks/playlists,
      // filtered to the in-scope providers): the Daft Punk artist, the
      // Random Access Memories album, and the Get Lucky track with its
      // provider and formatted duration.
      await expect(
        rows.filter({ has: page.getByText('Daft Punk', { exact: true }) }).first(),
      ).toBeVisible()
      await expect(
        rows.filter({ has: page.getByText('Random Access Memories', { exact: true }) }).first(),
      ).toBeVisible()
      const getLucky = rows.filter({ hasText: 'Get Lucky' })
      await expect(getLucky).toHaveCount(1)
      await expect(getLucky.getByText('Daft Punk')).toBeVisible()
      await expect(getLucky.getByText('track', { exact: true })).toBeVisible()
      await expect(getLucky.getByText(SPOTIFY)).toBeVisible()
      await expect(getLucky.getByText('6:09')).toBeVisible()

      // The AppBar retitles to the search view (D3).
      await expect(page.getByRole('banner').getByRole('heading', { name: 'Search' })).toBeVisible()

      // <2 chars → hint, no fetch, previous results gone.
      await searchField.fill('D')
      await expect(page.getByText('Type at least 2 characters to search')).toBeVisible()
      await expect(rows.filter({ hasText: 'Get Lucky' })).toHaveCount(0)

      // Clear → the previous view (Library) returns without another fetch.
      // (The U3 "Library placeholder" text is gone since unit-05 S2: the real
      // Library view is the previous view — identified by its search field +
      // "N of M" header, shape-agnostic to whatever the shared DB holds.)
      await page.getByRole('button', { name: 'clear search' }).click()
      await expect(page.getByRole('textbox', { name: 'library search' })).toBeVisible()
      await expect(page.getByText(/^\d+ of \d+$/)).toBeVisible()
      await expect(
        page.getByRole('banner').getByRole('heading', { name: 'Library' }),
      ).toBeVisible()
      await expect(rows.filter({ hasText: 'Get Lucky' })).toHaveCount(0)
    })
  })
}
