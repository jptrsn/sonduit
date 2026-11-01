import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-04 step 3, criterion 6 (e2e, OBSERVED): the playback-launch journeys
// through the real stack (uvicorn + mock MA, workers: 1). Journey 1: seeded
// static playlist → drawer → PlaylistView header "Play on…" → picker lists
// the fixture players with Kitchen ENABLED and Bedroom DISABLED
// (aria-disabled + "unavailable" — the U4/S2 picker pins) → Kitchen →
// success Snackbar + the POST observed on the wire (exactly ONE, frozen
// {player_id, playlist_id} body) → the MOCK state observed through
// GET /api/players/kitchen-speaker/queue: state "playing", current_item the
// playlist's FIRST seeded track (the D7 "play playlist X on Kitchen → bar
// shows track 1" observation). Journey 2: seeded Library row → right-click
// menu (THREE actions, invariant 29) → "Play on…" → Kitchen → Snackbar →
// queue current_item = that track ({player_id, track_id} body). Both
// journeys × both Ingress shapes (the context-menu.spec matrix).
//
// Queue truth comes from the MOCK, never just the Snackbar (AGENTS.md: the
// behaviour must be observed). The queue is shared suite-wide (one mock,
// last write wins) — every queue assertion happens inside its own test,
// immediately after its own play, and each journey plays its OWN distinct
// first track so the readback identifies the journey.
//
// Shared harness DB (workers: 1, invariant 28): TRACK identities are STABLE
// (f-1 = the Midnight City browse fixture, deduped; pb-* ids fixed per
// shape) so the catalog contribution is bounded regardless of re-runs; only
// the PLAYLIST names carry the per-run STAMP. Identity headers are never
// set (invariant 25) — the queue GET rides the same page context as the
// browser's POST (we are the browser/proxy).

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
const KITCHEN = 'kitchen-speaker'
// One stamp per spec-file load (the context-menu.spec pattern): stable
// across the tests of one shape, different on every harness run.
const STAMP = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`

// The picker's success text (PlayerPickerDialog: `Playing on “${name}”`).
const KITCHEN_SUCCESS = 'Playing on “Kitchen Speaker”'
// compose_uri (app/playback/plan.py): {provider}://track/{provider_item_id}.
const uriOf = (providerItemId: string): string => `${LOCAL}://track/${providerItemId}`

const pathname = (url: string): string => new URL(url).pathname
const isPlayUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/playback-plan/play`
const isPlayersUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/players`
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

// Open a playlist from the drawer's Static section (entry accessible name
// `${name} ${count} tracks`) and land on its PlaylistView.
async function openFromDrawer(page: Page, shape: Shape, name: string, tracks: number): Promise<number> {
  await gotoApp(page, shape)
  const region = page.getByRole('region', { name: 'Playlists' })
  await expect(region.getByRole('heading', { name: 'Static Playlists' })).toBeVisible()
  const items = await page.request.get(`${shape.path}api/playlists`)
  expect(items.ok()).toBeTruthy()
  const list = (await items.json()) as { id: number; name: string }[]
  const id = list.find((p) => p.name === name)!.id
  await staticList(page)
    .getByRole('button', { name: `${name} ${tracks} track${tracks === 1 ? '' : 's'}` })
    .click()
  await expect(page).toHaveURL(new RegExp(`#/playlists/${id}$`))
  return id
}

// The picker half shared by both journeys: the dialog is open, the GET
// /api/players already observed (the caller registered the matcher before
// the trigger click) → assert the enabled/disabled fixture matrix → click
// Kitchen → EXACTLY ONE play POST with the frozen body → success Snackbar →
// dialog closed (the picker's own success close).
async function playOnKitchen(
  page: Page,
  shape: Shape,
  expectedBody: string,
): Promise<void> {
  const picker = dialog(page)
  await expect(picker.getByText('Play on…')).toBeVisible()
  const kitchen = picker.getByRole('button', { name: 'Kitchen Speaker' })
  const bedroom = picker.getByRole('button', { name: /Bedroom Speaker/ })
  await expect(kitchen).toBeEnabled()
  // The U4/S2 picker pins: unavailable renders disabled (div-based
  // ButtonBase → aria-disabled) with the "unavailable" caption.
  await expect(bedroom).toHaveAttribute('aria-disabled', 'true')
  await expect(bedroom.getByText('unavailable')).toBeVisible()

  const posts: string[] = []
  page.on('request', (request) => {
    if (isPlayUrl(shape, request.url()) && request.method() === 'POST') {
      posts.push(String(request.postData()))
    }
  })
  const played = page.waitForResponse(
    (response) => isPlayUrl(shape, response.url()) && response.request().method() === 'POST',
  )
  await kitchen.click()
  const response = await played
  expect(response.status()).toBe(200)
  expect(posts).toHaveLength(1)
  expect(posts[0]).toBe(expectedBody)

  await expect(page.getByText(KITCHEN_SUCCESS)).toBeVisible()
  await expect(dialog(page)).toHaveCount(0)
}

// The mock-state proof (never just the Snackbar): GET the queue through the
// SAME page context as the play (identity headers are never set client-side
// — invariant 25). `title` is asserted only when the URI resolves to a mock
// fixture track (unknown URIs carry the URI as their stamped name).
async function expectQueuePlayingFirst(
  page: Page,
  shape: Shape,
  uri: string,
  title?: string,
): Promise<void> {
  const response = await page.request.get(`${shape.path}api/players/${KITCHEN}/queue`)
  expect(response.ok()).toBeTruthy()
  const queue = (await response.json()) as {
    state: string
    current_item: { uri: string; title: string | null } | null
  }
  expect(queue.state).toBe('playing')
  expect(queue.current_item?.uri).toBe(uri)
  if (title !== undefined) {
    expect(queue.current_item?.title).toBe(title)
  }
}

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — playback launch`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    // Criterion 6, header entry point: seeded static playlist (first track
    // = the Midnight City fixture identity so the queue readback carries a
    // real title) → header "Play on…" → picker matrix → Kitchen → Snackbar →
    // mock queue shows track 1.
    test('playlist header "Play on…" → picker (Kitchen enabled, Bedroom disabled) → Kitchen → Snackbar → queue shows the first seeded track', async ({
      page,
    }) => {
      const name = `PB Header ${shape.name} ${STAMP}`
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name,
          is_smart: false,
          items: [
            { provider: LOCAL, provider_item_id: 'f-1', title: 'Midnight City' },
            { provider: LOCAL, provider_item_id: `pb-header-${shape.name}-2`, title: 'PB Header Two' },
            { provider: LOCAL, provider_item_id: `pb-header-${shape.name}-3`, title: 'PB Header Three' },
          ],
        },
      })
      expect(seed.ok()).toBeTruthy()
      const created = (await seed.json()) as { id: number; track_count: number }
      expect(created.track_count).toBe(3)

      const id = await openFromDrawer(page, shape, name, 3)
      const trigger = page.getByRole('main').getByRole('button', { name: 'Play on…' })
      await expect(trigger).toBeVisible()

      // The picker fetches GET /api/players ONCE per open (register first).
      const playersLoaded = page.waitForResponse(
        (response) => isPlayersUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await trigger.click()
      await playersLoaded

      await playOnKitchen(page, shape, `{"player_id":"${KITCHEN}","playlist_id":${created.id}}`)
      expect(id).toBe(created.id)
      await expectQueuePlayingFirst(page, shape, uriOf('f-1'), 'Midnight City')
    })

    // Criterion 6, context-menu entry point: seeded Library row → right-click
    // (THREE menu items, invariant 29) → "Play on…" → Kitchen → Snackbar →
    // queue current_item = that track.
    test('Library row right-click → "Play on…" → Kitchen → Snackbar → queue shows that track', async ({
      page,
    }) => {
      // Stable track identity (bounded catalog); seeded through the frozen
      // one-POST playlist journey (the context-menu.spec pattern) so the
      // row is indexed in the Library.
      const targetTitle = `PB Ctx Target ${shape.name}`
      const providerItemId = `pb-ctx-target-${shape.name}`
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name: `PB Ctx ${shape.name} ${STAMP}`,
          is_smart: false,
          items: [{ provider: LOCAL, provider_item_id: providerItemId, title: targetTitle }],
        },
      })
      expect(seed.ok()).toBeTruthy()
      const found = (await (
        await page.request.get(
          `${shape.path}api/tracks?limit=1&q=${encodeURIComponent(targetTitle)}`,
        )
      ).json()) as { items: { id: number }[] }
      expect(found.items).toHaveLength(1)
      const trackId = found.items[0]!.id

      await freshLibrary(page, shape)
      await searchLibrary(page, shape, targetTitle)
      const row = rows(page).filter({ hasText: targetTitle })
      await expect(row).toHaveCount(1)
      await row.click({ button: 'right' })
      await expect(menu(page).getByRole('menuitem', { name: 'New playlist with this track' })).toBeVisible()
      await expect(menu(page).getByRole('menuitem', { name: 'Add to playlist…' })).toBeVisible()

      const playersLoaded = page.waitForResponse(
        (response) => isPlayersUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await menu(page).getByRole('menuitem', { name: 'Play on…' }).click()
      await playersLoaded

      await playOnKitchen(page, shape, `{"player_id":"${KITCHEN}","track_id":${trackId}}`)
      await expectQueuePlayingFirst(page, shape, uriOf(providerItemId))
    })
  })
}
