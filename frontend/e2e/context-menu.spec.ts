import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 5, criteria 7–8 (e2e, OBSERVED — the intent's core journey):
// the D6 context menu through the real stack. Criterion 7: right-click the
// "Midnight City" browse track row (both shapes) → menu with the two D6
// actions → "New playlist with this track" + name → the drawer's Static
// section shows it with track_count 1 → opening it shows the Midnight City
// row (title/artist/album/duration, D8 artwork placeholder) → the Library
// (fresh navigation) contains "Midnight City": the trigger-(a) lazy
// indexing fired through the SINGLE POST /playlists {items:[…]} round trip
// (the Library list is the observation — no direct DB access). Criterion 8:
// the add-to flow from a seeded Library row → the dialog lists ONLY static
// playlists (the created smart playlist must NOT be listed) → the 200
// membership shows the track exactly once on re-opening, and repeating the
// add keeps track_count unchanged (server-side idempotency observed).
// Mirrors library.spec's two-shape pattern (bare + Ingress prefix).
//
// Shared harness DB (workers: 1): PLAYLIST names carry the shape AND a
// per-run stamp (unique per run, no accumulation). TRACK identities are
// deliberately STABLE (Midnight City = the browse fixture; one 'Ctx Target
// <shape>' per shape) — get_or_insert_track dedupes by
// (provider, provider_item_id), so this spec's catalog contribution is
// bounded to exactly 3 rows regardless of re-runs; library.spec pre-seeds
// the same three identities, which keeps its exact catalog totals
// order-independent. This spec only READS the browse tree (Local Files) —
// provider scope is untouched, so no restore step is needed
// (browse.spec's discipline applies to scope-writers).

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
// One stamp per spec-file load: stable across the two tests of one shape,
// different on every harness run.
const STAMP = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`

const pathname = (url: string): string => new URL(url).pathname
const isListUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/playlists`
const isItemsUrl = (shape: Shape, url: string): boolean =>
  new RegExp(`^${shape.path.replace(/\/$/, '')}/api/playlists/\\d+/items$`).test(pathname(url))
const isTracksUrl = (shape: Shape, url: string): boolean =>
  pathname(url).startsWith(`${shape.path}api/tracks`)

const rows = (page: Page) => page.locator('tbody tr[data-index]')
const staticList = (page: Page) => page.getByRole('list', { name: 'static playlists' })
const searchBox = (page: Page) => page.getByRole('textbox', { name: 'library search' })
const menu = (page: Page) => page.getByRole('menu')
const dialog = (page: Page) => page.getByRole('dialog')

async function gotoApp(page: Page, shape: Shape, hash = '#/library'): Promise<void> {
  await page.goto(`${shape.path}${hash}`)
  await expect(page).toHaveTitle('Sonduit')
  // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder shares
  // <title>Sonduit</title> — the SPA must be what is served.
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
}

// Fresh document load at #/library (full reload → GET /api/tracks from zero).
async function freshLibrary(page: Page, shape: Shape): Promise<void> {
  await page.goto(`${shape.path}#/library`)
  await page.reload()
  await expect(page).toHaveTitle('Sonduit')
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
  await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
}

async function searchLibrary(page: Page, shape: Shape, q: string): Promise<void> {
  const searched = page.waitForResponse(
    (response) =>
      isTracksUrl(shape, response.url()) && response.url().includes(`q=${encodeURIComponent(q)}`),
  )
  await searchBox(page).fill(q)
  await searched
}

// Right-click a row → the D6 menu, and assert both frozen actions are shown.
async function rightClickAndAssertMenu(page: Page, row: ReturnType<Page['locator']>): Promise<void> {
  await row.click({ button: 'right' })
  await expect(menu(page).getByRole('menuitem', { name: 'New playlist with this track' })).toBeVisible()
  await expect(menu(page).getByRole('menuitem', { name: 'Add to playlist…' })).toBeVisible()
}

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — context menu`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    // Criterion 7 — the intent's core journey (OBSERVED).
    test('right-click Midnight City → instant create → drawer track_count 1 → open shows the row → Library contains it (trigger-(a) via the single POST)', async ({
      page,
    }) => {
      const name = `From Browse ${shape.name} ${STAMP}`

      // Browse to the Local Files `Music` level (read-only — scope untouched).
      await gotoApp(page, shape, `#/providers/${LOCAL}?path=${encodeURIComponent(`${LOCAL}://Music`)}`)
      const midnight = rows(page).filter({ hasText: 'Midnight City' })
      await expect(midnight).toHaveCount(1)

      // Right-click → the menu shows BOTH D6 actions.
      await rightClickAndAssertMenu(page, midnight)

      // "New playlist with this track" → name dialog → EXACTLY one POST.
      await menu(page).getByRole('menuitem', { name: 'New playlist with this track' }).click()
      const createDialog = dialog(page)
      await expect(createDialog).toBeVisible()
      await createDialog.getByRole('textbox', { name: 'playlist name' }).fill(name)
      const postRequests: string[] = []
      page.on('request', (request) => {
        if (isListUrl(shape, request.url()) && request.method() === 'POST') {
          postRequests.push(String(request.postData()))
        }
      })
      const created = page.waitForResponse(
        (response) =>
          isListUrl(shape, response.url()) &&
          response.request().method() === 'POST' &&
          response.status() === 201,
      )
      // The seam's drawer refetch rides immediately on the 201 — register
      // its matcher BEFORE the click.
      const refetched = page.waitForResponse(
        (response) => isListUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await createDialog.getByRole('button', { name: 'Create' }).click()
      const response = await created
      expect(postRequests).toHaveLength(1)
      const body = (await response.json()) as { id: number; name: string; track_count: number }
      expect(body.name).toBe(name)
      expect(body.track_count).toBe(1)

      // The success Snackbar (the navigation offer exists; the journey below
      // opens via the DRAWER entry per the criterion).
      await expect(page.getByText(/Created/)).toBeVisible()

      // The drawer's Static section shows it with track_count 1 (refetched
      // through the frozen PLAYLISTS_CHANGED_EVENT seam — a real GET).
      const entry = staticList(page).getByRole('button', { name: `${name} 1 track` })
      await refetched
      await expect(entry).toBeVisible()

      // Open it (click entry) → the Midnight City row: the em-dash name join
      // (title, M83, album), 245 s → "4:05", D8 artwork placeholder.
      await entry.click()
      await expect(page).toHaveURL(new RegExp(`#/playlists/${body.id}$`))
      const itemRow = rows(page).filter({ hasText: 'Midnight City' })
      await expect(itemRow).toHaveCount(1)
      await expect(itemRow.getByText('Midnight City')).toBeVisible()
      await expect(itemRow.getByText('M83')).toBeVisible()
      await expect(itemRow.getByText("Hurry Up, We're Dreaming")).toBeVisible()
      await expect(itemRow.getByText('4:05')).toBeVisible()
      await expect(itemRow.locator('[data-testid="artwork-placeholder"]')).toHaveCount(1)

      // Library (fresh navigation) now contains "Midnight City": the
      // trigger-(a) lazy indexing fired through the SINGLE POST round trip.
      await freshLibrary(page, shape)
      await searchLibrary(page, shape, 'Midnight City')
      await expect(rows(page).filter({ hasText: 'Midnight City' })).toHaveCount(1)
    })

    // Criterion 8 — add-to-existing (OBSERVED), incl. the !is_smart filter
    // and server-side idempotency. Depends on the criterion-7 playlist.
    test('Library right-click → Add to playlist… lists only statics (not the smart) → add → exactly once on reopen → repeat keeps track_count', async ({
      page,
    }) => {
      const fromBrowse = `From Browse ${shape.name} ${STAMP}`
      // Stable track identity (see the header comment): deduped on re-run.
      const targetTitle = `Ctx Target ${shape.name}`
      const smartName = `Ctx Smart ${shape.name} ${STAMP}`

      // Seed the library row (and a static playlist of its own) through the
      // frozen one-POST journey; also create a SMART playlist via the API —
      // the add dialog must never list it.
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name: `Ctx Seed ${shape.name} ${STAMP}`,
          is_smart: false,
          items: [
            {
              provider: LOCAL,
              provider_item_id: `ctx-target-${shape.name}`,
              title: targetTitle,
            },
          ],
        },
      })
      expect(seed.ok()).toBeTruthy()
      const smart = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name: smartName,
          is_smart: true,
          rules: { logic: 'ALL', conditions: [], limit: 10, sort: { field: 'title', direction: 'asc' } },
        },
      })
      expect(smart.ok()).toBeTruthy()

      // Library → search the seeded row → right-click → the D6 menu.
      await freshLibrary(page, shape)
      await searchLibrary(page, shape, targetTitle)
      const row = rows(page).filter({ hasText: targetTitle })
      await expect(row).toHaveCount(1)
      await rightClickAndAssertMenu(page, row)

      // "Add to playlist…" → the dialog lists ONLY static playlists.
      await menu(page).getByRole('menuitem', { name: 'Add to playlist…' }).click()
      const addDialog = dialog(page)
      await expect(addDialog.getByRole('radio', { name: fromBrowse })).toBeVisible()
      // The !is_smart filter: the smart playlist is NOT listed.
      await expect(addDialog.getByRole('radio', { name: smartName })).toHaveCount(0)

      // Select + confirm → ONE POST /playlists/{id}/items {items:[identity]}.
      await addDialog.getByRole('radio', { name: fromBrowse }).click()
      const postRequests: string[] = []
      page.on('request', (request) => {
        if (request.method() === 'POST' && isItemsUrl(shape, request.url())) {
          postRequests.push(String(request.postData()))
        }
      })
      const added = page.waitForResponse(
        (response) =>
          isItemsUrl(shape, response.url()) &&
          response.request().method() === 'POST' &&
          response.status() === 200,
      )
      // The seam's drawer refetch rides on the 200 — register before the click.
      const refetched = page.waitForResponse(
        (response) => isListUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await addDialog.getByRole('button', { name: 'Add' }).click()
      const addedResponse = await added
      expect(postRequests).toHaveLength(1)
      expect(JSON.parse(postRequests[0] ?? '{}')).toEqual({
        items: [
          {
            provider: LOCAL,
            provider_item_id: `ctx-target-${shape.name}`,
            title: targetTitle,
            artist: null,
            album: null,
            duration: null,
            artwork_url: null,
          },
        ],
      })
      // The 200 body is the updated membership: target present exactly once
      // (alongside the Midnight City instant-create).
      const membership = (await addedResponse.json()) as Array<{ title: string }>
      expect(membership.filter((item) => item.title === targetTitle)).toHaveLength(1)

      // The drawer refetched through the seam (GET observed) and the entry
      // now reads 2 tracks (1 from instant-create + the added target).
      const entry = staticList(page).getByRole('button', { name: `${fromBrowse} 2 tracks` })
      await refetched
      await expect(entry).toBeVisible()

      // Re-open "From Browse": the track appears EXACTLY ONCE.
      await entry.click()
      const targetRow = rows(page).filter({ hasText: targetTitle })
      await expect(targetRow).toHaveCount(1)

      // Repeat the add (server-side idempotency): the track_count is read
      // from the refetched drawer secondary and must be UNCHANGED.
      await freshLibrary(page, shape)
      await searchLibrary(page, shape, targetTitle)
      await rightClickAndAssertMenu(
        page,
        rows(page).filter({ hasText: targetTitle }),
      )
      await menu(page).getByRole('menuitem', { name: 'Add to playlist…' }).click()
      const addDialog2 = dialog(page)
      await addDialog2.getByRole('radio', { name: fromBrowse }).click()
      const addedAgain = page.waitForResponse(
        (response) =>
          isItemsUrl(shape, response.url()) &&
          response.request().method() === 'POST' &&
          response.status() === 200,
      )
      const refetchedAgain = page.waitForResponse(
        (response) => isListUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await addDialog2.getByRole('button', { name: 'Add' }).click()
      await addedAgain
      await refetchedAgain
      // track_count UNCHANGED at 2 (a '3 tracks' entry never appears).
      await expect(
        staticList(page).getByRole('button', { name: `${fromBrowse} 3 tracks` }),
      ).toHaveCount(0)
      await expect(
        staticList(page).getByRole('button', { name: `${fromBrowse} 2 tracks` }),
      ).toBeVisible()
    })
  })
}
