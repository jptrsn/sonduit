import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 3, criterion 5 (e2e, OBSERVED): static playlist CRUD through
// the drawer — New "Road Trip" via the dialog → appears under Static
// Playlists with track_count 0; overflow → Rename → "Road Trip 2" reflected
// on refetch; overflow → Delete → confirm → gone. The refetches are
// observed as real GET /api/playlists round trips (track_count is refetch
// truth, never local bookkeeping). The blank-name gate is the vitest half
// of the criterion. Mirrors app-shell.spec's two-shape pattern (bare +
// Ingress prefix).
//
// Shared harness DB (workers: 1): library.spec's "Seed Lib 250" is the
// other playlist present; every assertion here is scoped to the entry under
// test, and this spec deletes what it creates.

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

const pathname = (url: string): string => new URL(url).pathname
// GET /api/playlists (bare: /api/playlists; prefixed: /api/sonduit/api/playlists).
const isListUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/playlists`
// /api/playlists/{id} in either serving shape.
const isItemUrl = (url: string): boolean => /\/api\/playlists\/\d+$/.test(pathname(url))

const playlistsRegion = (page: Page) => page.getByRole('region', { name: 'Playlists' })
const staticList = (page: Page) => page.getByRole('list', { name: 'static playlists' })

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — playlists`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('New "Road Trip" → Static Playlists (track_count 0) → Rename → "Road Trip 2" → Delete (confirm) → gone', async ({
      page,
    }) => {
      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      // Harness sanity (AGENTS.md two-claim rule): the SPA must be what is
      // served (the U2 placeholder shares <title>Sonduit</title>).
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      const region = playlistsRegion(page)
      await expect(region.getByRole('heading', { name: 'Static Playlists' })).toBeVisible()
      const list = staticList(page)
      await expect(list.getByText('Road Trip', { exact: true })).toHaveCount(0)

      // --- New via the dialog → exactly one POST → 201.
      await region.getByRole('button', { name: 'new static playlist' }).click()
      const createDialog = page.getByRole('dialog')
      await expect(createDialog).toBeVisible()
      await createDialog.getByRole('textbox', { name: 'playlist name' }).fill('Road Trip')
      const created = page.waitForResponse(
        (response) =>
          isListUrl(shape, response.url()) &&
          response.request().method() === 'POST' &&
          response.status() === 201,
      )
      await createDialog.getByRole('button', { name: 'Create' }).click()
      await created
      await expect(createDialog).toHaveCount(0) // dialog closes on success

      // Appears under Static Playlists with track_count 0.
      await expect(list.getByText('Road Trip', { exact: true })).toBeVisible()
      await expect(list.getByText('0 tracks', { exact: true })).toBeVisible()

      // --- Overflow → Rename (prefilled dialog) → PATCH {name} → the new
      // name is visible only after the observed refetch (GET) — server
      // truth, not a local label edit.
      await region.getByRole('button', { name: 'playlist actions Road Trip' }).click()
      await page.getByRole('menuitem', { name: 'Rename' }).click()
      const renameDialog = page.getByRole('dialog')
      const nameField = renameDialog.getByRole('textbox', { name: 'playlist name' })
      await expect(nameField).toHaveValue('Road Trip')
      const patched = page.waitForResponse(
        (response) =>
          isItemUrl(response.url()) &&
          response.request().method() === 'PATCH' &&
          response.status() === 200,
      )
      const refetchedAfterRename = page.waitForResponse(
        (response) =>
          isListUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await nameField.fill('Road Trip 2')
      await renameDialog.getByRole('button', { name: 'Save' }).click()
      await patched
      await refetchedAfterRename
      await expect(
        region.getByRole('button', { name: 'playlist actions Road Trip 2' }),
      ).toBeVisible()
      await expect(list.getByText('Road Trip', { exact: true })).toHaveCount(0)

      // --- Overflow → Delete → confirm dialog → DELETE 204 → refetch →
      // gone.
      await region.getByRole('button', { name: 'playlist actions Road Trip 2' }).click()
      await page.getByRole('menuitem', { name: 'Delete' }).click()
      const confirmDialog = page.getByRole('dialog')
      await expect(confirmDialog).toBeVisible()
      const deleted = page.waitForResponse(
        (response) =>
          isItemUrl(response.url()) &&
          response.request().method() === 'DELETE' &&
          response.status() === 204,
      )
      const refetchedAfterDelete = page.waitForResponse(
        (response) =>
          isListUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await confirmDialog.getByRole('button', { name: 'Delete' }).click()
      await deleted
      await refetchedAfterDelete
      await expect(list.getByText('Road Trip 2', { exact: true })).toHaveCount(0)

      // D11 (this unit's smart half): the smart "New" placeholder was the
      // unit-05 stand-in for the rule editor — unit-06 step 3 replaced it
      // (the button now opens the dialog; the editor journey is
      // smart.spec.ts's subject, not this CRUD spec's).
      const smartNew = region.getByRole('button', { name: 'new smart playlist' })
      await expect(smartNew).toBeEnabled()
    })
  })
}

// ---------------------------------------------------------------------------
// Unit-05 step 4, criterion 6 (e2e, OBSERVED): the playlist items view.
// A static playlist created through the real API with 3 items opens from
// the drawer into dense position order (1-based display of the dense
// 0-based `position`); Remove on the middle item → survivors renumber
// (1,2,3 → 1,2) via the observed DELETE 204 + items refetch, and
// navigating away and back agrees (server's dense renumbering is observed,
// not assumed); Move down on the first item swaps it with the second — the
// PATCH response (the full updated list) is asserted AND the reopened view
// agrees. Fresh playlists per assertion (unique stamped names) so the two
// journeys cannot couple.
// ---------------------------------------------------------------------------

const isItemsUrl = (url: string): boolean => /\/api\/playlists\/\d+\/items$/.test(pathname(url))
const isItemDeleteUrl = (url: string): boolean =>
  /\/api\/playlists\/\d+\/items\/\d+$/.test(pathname(url))

// Adapter column order: position, artwork, title, … (1-based nth-child).
const positionCells = (page: Page) => page.locator('tbody tr[data-index] td:nth-child(1)')
const itemTitleCells = (page: Page) => page.locator('tbody tr[data-index] td:nth-child(3)')

async function createItemsPlaylist(
  page: Page,
  shape: Shape,
  name: string,
  titles: string[],
): Promise<void> {
  // STABLE track identities (invariant 28 — the harness DB persists across
  // reuse-server runs): get_or_insert_track dedupes on
  // (provider, provider_item_id), so re-seeding never grows the catalog.
  // Only the PLAYLIST name is per-run-stamped (callers), which cannot
  // affect any catalog total.
  const items = titles.map((title, index) => ({
    provider: 'local--1',
    provider_item_id: `items-journey-${shape.name}-${index + 1}`,
    title,
  }))
  const response = await page.request.post(`${shape.path}api/playlists`, {
    data: { name, is_smart: false, items },
  })
  expect(response.ok()).toBeTruthy()
}

// Fresh document load at #/library (the drawer lists the stamped playlist),
// then open it from the Static Playlists section. The entry button's full
// accessible name is `${name} ${count} tracks` (primary + secondary — the
// drawer-test convention); the exact name also disambiguates it from the
// entry's `playlist actions …` overflow button.
async function openFromDrawer(
  page: Page,
  shape: Shape,
  name: string,
  tracks: number,
): Promise<void> {
  await page.goto(`${shape.path}#/library`)
  await expect(page).toHaveTitle('Sonduit')
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
  const region = playlistsRegion(page)
  await expect(region.getByRole('heading', { name: 'Static Playlists' })).toBeVisible()
  await region.getByRole('button', { name: `${name} ${tracks} track${tracks === 1 ? '' : 's'}` }).click()
}

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — playlist items`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('3 items render at 1,2,3 → Remove the middle → survivors 1,2 (refetch) → reopen agrees', async ({
      page,
    }) => {
      const name = `Items Remove ${shape.name} ${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      await createItemsPlaylist(page, shape, name, ['Item A', 'Item B', 'Item C'])

      await openFromDrawer(page, shape, name, 3)
      await expect(itemTitleCells(page)).toHaveText(['Item A', 'Item B', 'Item C'])
      await expect(positionCells(page)).toHaveText(['1', '2', '3'])

      await page.getByRole('button', { name: 'item actions Item B' }).click()
      const removed = page.waitForResponse(
        (response) =>
          isItemDeleteUrl(response.url()) &&
          response.request().method() === 'DELETE' &&
          response.status() === 204,
      )
      const refetched = page.waitForResponse(
        (response) => isItemsUrl(response.url()) && response.request().method() === 'GET',
      )
      await page.getByRole('menuitem', { name: 'Remove' }).click()
      await removed
      await refetched
      await expect(itemTitleCells(page)).toHaveText(['Item A', 'Item C'])
      await expect(positionCells(page)).toHaveText(['1', '2'])

      // Navigate away and back → the reopened view refetches from the
      // server: the dense renumbering (1,2) is observed, not client state.
      // (The drawer's track_count is now 2 — the seam refetched on Remove.)
      await openFromDrawer(page, shape, name, 2)
      await expect(itemTitleCells(page)).toHaveText(['Item A', 'Item C'])
      await expect(positionCells(page)).toHaveText(['1', '2'])
    })

    test('Move down on the first item swaps the first two (PATCH list observed) → reopen agrees', async ({
      page,
    }) => {
      const name = `Items Move ${shape.name} ${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      await createItemsPlaylist(page, shape, name, ['Item A', 'Item B'])

      await openFromDrawer(page, shape, name, 2)
      await expect(itemTitleCells(page)).toHaveText(['Item A', 'Item B'])
      await expect(positionCells(page)).toHaveText(['1', '2'])

      const moved = page.waitForResponse(
        (response) =>
          isItemsUrl(response.url()) &&
          response.request().method() === 'PATCH' &&
          response.status() === 200,
      )
      await page.getByRole('button', { name: 'item actions Item A' }).click()
      await page.getByRole('menuitem', { name: 'Move down' }).click()
      const response = await moved
      // The PATCH response is the full updated (re-densified) list — the
      // view renders exactly this, no extra GET.
      const updated = (await response.json()) as Array<{ title: string }>
      expect(updated.map((row) => row.title)).toEqual(['Item B', 'Item A'])
      await expect(itemTitleCells(page)).toHaveText(['Item B', 'Item A'])
      await expect(positionCells(page)).toHaveText(['1', '2'])

      // Navigate away and back → server truth agrees with the swap (a move
      // changes order, never the count, so the drawer still reads 2 tracks).
      await openFromDrawer(page, shape, name, 2)
      await expect(itemTitleCells(page)).toHaveText(['Item B', 'Item A'])
      await expect(positionCells(page)).toHaveText(['1', '2'])
    })
  })
}
