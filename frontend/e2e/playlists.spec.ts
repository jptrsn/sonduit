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

      // D11 (this unit's smart half): the smart "New" is the unit-06
      // placeholder — disabled + tooltip, no dialog, no request.
      const smartNew = region.getByRole('button', { name: 'new smart playlist' })
      await expect(smartNew).toBeDisabled()
      await smartNew.hover({ force: true })
      await expect(page.getByText('Rule editor lands in unit-06')).toBeVisible()
    })
  })
}
