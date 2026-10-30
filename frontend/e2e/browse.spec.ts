import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-04 e2e (criteria 9, 10 + the OBSERVED row-shape criterion + the e2e
// half of criterion 7): the Providers-tree → browse journey, folder
// navigation with the AppBar breadcrumb, the `..` row, the Midnight City row
// (fixture data through the frozen BrowseItem shape, with the D8 artwork
// placeholder observed when the mock MA's imageproxy URL is unservable), and
// the scope toggle. Mirrors app-shell.spec's two-shape pattern (bare +
// Ingress prefix).
//
// The harness runs workers: 1 against ONE shared SQLite file: the scope
// toggle runs LAST in each describe and always restores Spotify to
// in-scope, so no state leaks to the other specs.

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

const LOCAL = 'local--1'
const SPOTIFY = 'spotify--s'
// ma_fixtures.PROXY_LOCAL: the 64-hex imageproxy id on the local album art.
// The mock MA serves POST /api only, so GET-ing this imageproxy URL 404s —
// the Artwork onError → placeholder path is what's observable.
const PROXY_LOCAL = 'ef56'.repeat(16)

const browseUrl = (shape: Shape, providerId: string, path: string): string =>
  `${shape.path}#/providers/${providerId}?path=${encodeURIComponent(path)}`

const tree = (page: Page) => page.getByRole('region', { name: 'Providers' })
// App.tsx renders the drawer twice (temporary keepMounted + permanent); the
// testid matches BOTH copies, so provider rows are scoped to the visible
// (accessible) 'providers tree' list — role queries exclude the hidden copy.
const providerRow = (page: Page, providerId: string) =>
  page.getByRole('list', { name: 'providers tree' }).getByTestId(`provider-row-${providerId}`)
const rows = (page: Page) => page.getByRole('row')
// Row identified by a cell whose entire text is exactly `text` (folder
// rows, the `..` row, …).
const rowWithExact = (page: Page, text: string) =>
  rows(page).filter({ has: page.getByText(text, { exact: true }) })

async function gotoApp(page: Page, shape: Shape): Promise<void> {
  await page.goto(shape.path)
  await expect(page).toHaveTitle('Sonduit')
  // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder at
  // backend/app/static shares <title>Sonduit</title>, so the title alone
  // cannot prove the SPA is what is served — the placeholder must be absent.
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
}

// Click the Local Files provider row label → the table at ?path=local--1://.
async function openProviderTopLevel(page: Page, shape: Shape): Promise<void> {
  await gotoApp(page, shape)
  const localRow = providerRow(page, LOCAL)
  await expect(localRow).toBeVisible()
  await localRow.getByRole('button', { name: 'Local Files', exact: true }).click()
  await expect
    .poll(() => page.url())
    .toMatch(new RegExp(`#/providers/${LOCAL}\\?path=${encodeURIComponent(`${LOCAL}://`)}$`))
}

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — browse`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('tree → browse: lazy expand renders the provider top level; provider click loads the table', async ({
      page,
    }) => {
      await gotoApp(page, shape)

      const treeRegion = tree(page)
      await expect(treeRegion.getByText('Local Files')).toBeVisible()
      await expect(treeRegion.getByText('Spotify')).toBeVisible()
      await expect(treeRegion.getByText('Tidal')).toBeVisible()

      const localRow = providerRow(page, LOCAL)
      await expect(treeRegion.getByRole('button', { name: 'expand Local Files' })).toHaveCount(1)
      await treeRegion.getByRole('button', { name: 'expand Local Files' }).click()

      // Lazy level rendered: the provider's top level (fixture local--1://:
      // the `..` folder, the Music folder, the "No Metadata" track) appears
      // as child nodes inside the provider row — folders get their own
      // expand control, the media leaf gets none. (The path-less tree fetch
      // lands on `{provider}://` via backend/app/ma/client.py browse(),
      // pinned by backend/tests/test_ma_api.py:61 — the MA global root is
      // never what GET /providers/{id}/browse without path returns.)
      await expect(localRow.getByRole('button', { name: 'expand Music' })).toHaveCount(1)
      // F1 (review round 1, invariant 27): `..` is NOT an ordinary folder —
      // its own path/provider are fixture noise (the top-level `..` carries
      // "root"/"library"; fetching them 502s), so it gets NO expand control.
      await expect(localRow.getByRole('button', { name: 'expand ..' })).toHaveCount(0)
      await expect(localRow.getByRole('button', { name: 'expand No Metadata' })).toHaveCount(0)

      // The `..` LABEL navigates: expand Music, then click the `..` row
      // inside its level (the second `..` in DOM order) → central table at
      // the COMPUTED parent of the containing level (local--1://), never at
      // the row's own `path`.
      await localRow.getByRole('button', { name: 'expand Music' }).click()
      await expect(localRow.getByText('Midnight City')).toBeVisible()
      await localRow.getByRole('button', { name: '..', exact: true }).nth(1).click()
      await expect
        .poll(() => page.url())
        .toMatch(new RegExp(`#/providers/${LOCAL}\\?path=${encodeURIComponent(`${LOCAL}://`)}$`))

      // Provider row label click → central table for ?path=local--1://.
      await localRow.getByRole('button', { name: 'Local Files', exact: true }).click()
      await expect
        .poll(() => page.url())
        .toMatch(new RegExp(`#/providers/${LOCAL}\\?path=${encodeURIComponent(`${LOCAL}://`)}$`))

      // The local--1:// level = the Music folder + the "No Metadata" track;
      // Midnight City lives one level deeper and must not show yet.
      await expect(rowWithExact(page, 'Music')).toHaveCount(1)
      await expect(rowWithExact(page, 'No Metadata')).toHaveCount(1)
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(0)
    })

    test('folder navigation: Music row → Midnight City; breadcrumb segments navigate', async ({
      page,
    }) => {
      await openProviderTopLevel(page, shape)
      await expect(rowWithExact(page, 'Music')).toHaveCount(1)

      await rowWithExact(page, 'Music').click()
      await expect
        .poll(() => page.url())
        .toMatch(new RegExp(`path=${encodeURIComponent(`${LOCAL}://Music`)}$`))
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(1)

      // AppBar breadcrumb = the observable path stack: Local Files / Music.
      const breadcrumb = page.getByRole('navigation', { name: 'browse breadcrumb' })
      await expect(
        breadcrumb.getByRole('button', { name: 'Local Files', exact: true }),
      ).toBeVisible()
      await expect(breadcrumb.getByRole('button', { name: 'Music', exact: true })).toBeVisible()

      // Click the Local Files segment → back to the Music/No Metadata level.
      await breadcrumb.getByRole('button', { name: 'Local Files', exact: true }).click()
      await expect
        .poll(() => page.url())
        .toMatch(new RegExp(`path=${encodeURIComponent(`${LOCAL}://`)}$`))
      await expect(rowWithExact(page, 'Music')).toHaveCount(1)
      await expect(rowWithExact(page, 'No Metadata')).toHaveCount(1)
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(0)
    })

    test('the `..` row navigates up to the parent level', async ({ page }) => {
      await gotoApp(page, shape)
      await page.goto(browseUrl(shape, LOCAL, `${LOCAL}://Music`))
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(1)

      await rows(page)
        .filter({ has: page.getByText('..', { exact: true }) })
        .click()
      await expect
        .poll(() => page.url())
        .toMatch(new RegExp(`path=${encodeURIComponent(`${LOCAL}://`)}$`))

      // Parent level renders again: Music + No Metadata, no Midnight City.
      await expect(rowWithExact(page, 'Music')).toHaveCount(1)
      await expect(rowWithExact(page, 'No Metadata')).toHaveCount(1)
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(0)
    })

    test('Midnight City row: title/artist/album/duration + artwork placeholder (imageproxy unservable)', async ({
      page,
    }) => {
      const imageRequests: string[] = []
      page.on('request', (request) => {
        if (request.url().includes('/imageproxy/')) {
          imageRequests.push(request.url())
        }
      })
      await gotoApp(page, shape)
      await page.goto(browseUrl(shape, LOCAL, `${LOCAL}://Music`))

      const midnight = rows(page).filter({ hasText: 'Midnight City' })
      await expect(midnight).toHaveCount(1)
      await expect(midnight.getByText('Midnight City')).toBeVisible()
      await expect(midnight.getByText('M83')).toBeVisible()
      await expect(midnight.getByText("Hurry Up, We're Dreaming")).toBeVisible()
      await expect(midnight.getByText('4:05')).toBeVisible()
      await expect(midnight.getByText('track', { exact: true })).toBeVisible()

      // D8 observed live: the fixture artwork_url (mock imageproxy URL) is
      // requested verbatim, the mock MA cannot serve it, and the Artwork
      // component swaps in the placeholder — never a displayed broken <img>.
      await expect
        .poll(() => imageRequests.filter((url) => url.includes(`/imageproxy/${PROXY_LOCAL}`)).length)
        .toBeGreaterThan(0)
      await expect(midnight.locator('[data-testid="artwork-placeholder"]')).toHaveCount(1)
      await expect(midnight.locator('[data-testid="artwork-img"]')).toHaveCount(0)
    })

    test('scope toggle: Spotify off → not expandable, persists reload, direct URL → provider_disabled; restored', async ({
      page,
    }) => {
      await gotoApp(page, shape)

      const scopeSpotify = page.getByRole('switch', { name: 'scope Spotify' })
      await expect(scopeSpotify).toBeChecked()
      const putOff = page.waitForResponse(
        (response) =>
          response.url().includes(`/providers/${SPOTIFY}/config`) && response.status() === 200,
      )
      await scopeSpotify.click()
      await putOff

      // Out of scope: unchecked switch, and the node is no longer expandable.
      await expect(scopeSpotify).not.toBeChecked()
      await expect(tree(page).getByRole('button', { name: 'expand Spotify' })).toHaveCount(0)

      // Persisted server-side (provider_config): still unchecked after reload.
      await page.reload()
      await expect(scopeSpotify).not.toBeChecked()

      // Browsing the disabled provider via the table's direct URL shape is
      // impossible: the backend's structured provider_disabled 404 renders
      // the error state.
      await page.goto(browseUrl(shape, SPOTIFY, `${SPOTIFY}://`))
      const alert = page.getByRole('alert')
      await expect(alert).toContainText('provider_disabled')
      await expect(alert).toContainText(SPOTIFY)

      // Restore the shared DB for every later spec: Spotify back on, then
      // one reload proving re-expanded capability survived.
      await page.goto(shape.path)
      await expect(scopeSpotify).not.toBeChecked()
      const putOn = page.waitForResponse(
        (response) =>
          response.url().includes(`/providers/${SPOTIFY}/config`) && response.status() === 200,
      )
      await scopeSpotify.click()
      await putOn
      await expect(scopeSpotify).toBeChecked()
      await page.reload()
      await expect(scopeSpotify).toBeChecked()
      await expect(tree(page).getByRole('button', { name: 'expand Spotify' })).toBeVisible()
    })
  })
}
