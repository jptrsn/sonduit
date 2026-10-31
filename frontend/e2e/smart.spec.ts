import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-06 step 3, criteria 9–12 (e2e, OBSERVED): the smart-playlist journey
// through the real drawer + RuleEditorDialog. ONE chained journey per Ingress
// shape (9 → 10 → 12 share state): seed A–D through the frozen one-POST
// static journey with STABLE identities (invariant 28 — a reused harness DB
// must never grow; only the PLAYLIST names carry the per-run stamp, and the
// drawer shows those names, so the Smart names are stamped too); rate A 90 /
// B 40 by star click; Smart "New" → "Top Rated <stamp>", leaf rating >= 60,
// sort rating desc, limit 10 → EXACTLY ONE POST /api/playlists with the
// frozen D1 body → the drawer's Smart section shows it at track_count 1 →
// its items view shows exactly 'Smart A' (9). Rate C 80 → navigate away and
// back (server truth, not component state) → rows A then C, sort desc
// observed; rate A 10 → reopen → only C (10 — rating-driven membership at UI
// level). Overflow → 'Edit rules' → the editor is PRELOADED from the ONE
// GET /playlists/{id} → value 60→20 → Save → EXACTLY ONE PATCH {"rules":…} →
// 200 → items C then B, A's 10 excluded (12's Edit half). Read-only half
// (12): ZERO 'item actions' buttons on smart rows, while the row right-click
// menu carries BOTH D6 actions (they mutate TARGET playlists, never this
// smart membership — the U5 review-round-1 allowAddTo gate is reversed here).
// Criterion 11 is the separate cheap test: the first leaf's field Select
// equals the LIVE GET /api/playlists/rule-fields fields (count 11,
// 'last_skipped' in, 'mb_track_id' out — the endpoint drives the control,
// not a hardcoded list) and the limit input's min/max are the live bounds.
//
// Shared harness DB (workers: 1): every seed identity here is stable
// ("smart-seed-<shape>-<a..d>"); the PUT-ratings reset deterministically at
// each step's start (a rating PUT only fires its change event when the value
// actually changes — library.spec's observed lesson), so a reuse-server run
// starts from the same state as a fresh one. The smart playlist itself is
// per-run-stamped, so the two shapes never couple and a reused DB never
// collides on name.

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
const isListUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/playlists`
const isItemUrl = (url: string): boolean => /\/api\/playlists\/\d+$/.test(pathname(url))

// Adapter column order: position, artwork, title, … (1-based nth-child).
const itemTitleCells = (page: Page) => page.locator('tbody tr[data-index] td:nth-child(3)')

const playlistsRegion = (page: Page) => page.getByRole('region', { name: 'Playlists' })
const smartList = (page: Page) => page.getByRole('list', { name: 'smart playlists' })
const staticList = (page: Page) => page.getByRole('list', { name: 'static playlists' })

// The four seed tracks: STABLE identities (invariant 28 — the harness DB
// persists across reuse-server runs AND across the two shapes: one stable
// (provider, provider_item_id) per track, so get_or_insert_track dedups the
// shapes' re-seeding into the same four rows and the catalog never grows).
// Titles are stable too — the only per-run stamp is the SMART PLAYLIST NAME
// (the drawer shows it, so it must be run-unique; playlist names cannot
// affect any catalog total).
const SEED_TITLES = ['Smart A', 'Smart B', 'Smart C', 'Smart D'] as const
const seedId = (letter: string): string => `smart-seed-${letter}`

// Foreign rated rows the rules-based membership would otherwise pull in:
// library.spec's rating-persistence journey leaves its two stable
// 'Rating Probe <shape>' rows at 70 (it runs alphabetically before this
// spec, and the whole suite shares ONE harness DB — workers: 1). Re-seeding
// is library.spec's own reused-DB discipline (its test resets the probes
// before its own click), so zeroing them here is the same convention this
// spec follows for its own seeds: deterministic pre-state for the frozen
// rating >= 60 rule without touching anyone else's assertions.
const FOREIGN_PROBE_TITLES = ['Rating Probe bare', 'Rating Probe prefixed'] as const

async function seedTracks(page: Page, shape: Shape): Promise<void> {
  const response = await page.request.post(`${shape.path}api/playlists`, {
    data: {
      name: `Seed Smart Journey ${shape.name}`,
      is_smart: false,
      items: SEED_TITLES.map((title) => ({
        provider: 'local--1',
        provider_item_id: seedId(title.slice(-1).toLowerCase()),
        title,
      })),
    },
  })
  expect(response.ok()).toBeTruthy()

  // The probes may not exist yet when this spec is run in isolation —
  // zeroing is then a no-op (no rows match the search).
  for (const title of FOREIGN_PROBE_TITLES) {
    const found = (await (
      await page.request.get(`${shape.path}api/tracks?limit=1&q=${encodeURIComponent(title)}`)
    ).json()) as { items: { id: number }[] }
    for (const row of found.items) {
      const reset = await page.request.put(`${shape.path}api/tracks/${row.id}/rating`, {
        data: { rating: 0 },
      })
      expect(reset.ok()).toBeTruthy()
    }
  }
}

// The track's numeric id from the server (search by exact seeded title).
async function trackIdOf(page: Page, shape: Shape, title: string): Promise<number> {
  const body = (await (
    await page.request.get(
      `${shape.path}api/tracks?limit=1&q=${encodeURIComponent(title)}`,
    )
  ).json()) as { items: { id: number }[] }
  expect(body.items).toHaveLength(1)
  return body.items[0]!.id
}

// Set a rating deterministically through the frozen PUT contract BEFORE the
// star click: clicking an already-checked radio fires no change event and no
// PUT (library.spec's observed lesson), so resetting to 0 first guarantees
// the UI click below is the one mutation the assertions observe.
async function resetRating(page: Page, shape: Shape, title: string): Promise<void> {
  const id = await trackIdOf(page, shape, title)
  const reset = await page.request.put(`${shape.path}api/tracks/${id}/rating`, {
    data: { rating: 0 },
  })
  expect(reset.ok()).toBeTruthy()
}

// Rate a track through the Library star widget: server-side search locates
// the row in the virtualized window, then the click is dispatched ON the
// radio input (the half/full radios overlap at the label origin — a real
// pointer click cannot separate them; library.spec's evaluate-click pattern,
// the same activation path RatingStars' onChange listens to).
async function rateByStars(
  page: Page,
  shape: Shape,
  title: string,
  stars: string,
  expectedRating: number,
): Promise<void> {
  await resetRating(page, shape, title)
  await page.goto(`${shape.path}#/library`)
  await expect(page).toHaveTitle('Sonduit')
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
  await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()

  await page.getByRole('textbox', { name: 'library search' }).fill(title)
  const row = page
    .locator('tbody tr[data-index]')
    .filter({ has: page.getByText(title, { exact: true }) })
  await expect(row).toHaveCount(1)

  const putRating = page.waitForResponse(
    (response) =>
      /\/api\/tracks\/\d+\/rating$/.test(response.url()) &&
      response.request().method() === 'PUT',
  )
  await row
    .getByRole('radio', { name: `${stars} Stars` })
    .evaluate((el) => (el as HTMLInputElement).click())
  const put = await putRating
  expect(put.request().postData()).toBe(`{"rating":${expectedRating}}`)
  expect(put.status()).toBe(200)
}

// Fresh document load at #/library (a RELOAD, not a hash re-goto: the drawer
// refetches only through the seam, and a rating change dispatches nothing —
// so the track_count this click asserts on must come from a real
// GET /playlists, i.e. server truth), then open a playlist from the drawer
// (the entry button's accessible name is `${name} ${count} tracks`).
async function openFromDrawer(
  page: Page,
  shape: Shape,
  name: string,
  tracks: number,
  section: 'smart' | 'static',
): Promise<void> {
  await page.goto(`${shape.path}#/library`)
  await page.reload()
  await expect(page).toHaveTitle('Sonduit')
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
  const region = playlistsRegion(page)
  await expect(region.getByRole('heading', { name: 'Smart Playlists' })).toBeVisible()
  const list = section === 'smart' ? smartList(page) : staticList(page)
  await list
    .getByRole('button', { name: `${name} ${tracks} track${tracks === 1 ? '' : 's'}` })
    .click()
}

const stamp = (): string => `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — smart playlists`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    // One chained journey: create (9) → rating-driven membership (10) →
    // Edit rules + read-only row menu (12). Steps share the playlist and the
    // rating state on purpose — the criteria mirror each other at the UI.
    test('create via the dialog (ONE POST, D1 body) → track_count 1 → items = Smart A → rate C 80 → A,C sorted desc → rate A 10 → only C → Edit rules preloaded → PATCH value 20 → C,B → read-only row menu keeps BOTH D6 actions', async ({
      page,
    }) => {
      await seedTracks(page, shape)
      const name = `Top Rated ${shape.name} ${stamp()}`

      // Deterministic start for the ratings the journey asserts on.
      await resetRating(page, shape, 'Smart A')
      await resetRating(page, shape, 'Smart B')
      await resetRating(page, shape, 'Smart C')
      await resetRating(page, shape, 'Smart D')

      // --- Criterion 9: the create journey over the star widget.
      await rateByStars(page, shape, 'Smart A', '4.5', 90)
      await rateByStars(page, shape, 'Smart B', '2', 40)

      // Open the editor from the Smart section's New.
      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      const region = playlistsRegion(page)
      await expect(region.getByRole('heading', { name: 'Smart Playlists' })).toBeVisible()
      await region.getByRole('button', { name: 'new smart playlist' }).click()
      const editor = page.getByRole('dialog')
      await expect(editor).toBeVisible()
      await editor.getByRole('textbox', { name: 'playlist name' }).fill(name)

      // The first leaf: catalog-default field 'rating', operator '>=', value
      // 60. (The op Select carries the field's catalog operators only.)
      const leaf = editor.locator('[data-testid="rule-leaf-row"]').first()
      await expect(leaf.getByRole('combobox', { name: 'rule field' })).toContainText('rating')
      await leaf.getByRole('combobox', { name: 'rule operator' }).click()
      await page.getByRole('option', { name: '>=', exact: true }).click()
      await leaf.getByRole('spinbutton', { name: 'rule value' }).fill('60')

      // Root section: sort rating desc, limit 10. (Match ALL is the
      // catalog-default root logic — already pressed.)
      await editor.getByRole('combobox', { name: 'rule sort field' }).click()
      await page.getByRole('option', { name: 'rating', exact: true }).click()
      await editor.getByRole('combobox', { name: 'rule sort direction' }).click()
      await page.getByRole('option', { name: 'desc', exact: true }).click()
      await editor.getByRole('spinbutton', { name: 'rule limit' }).fill('10')

      // Save → EXACTLY ONE POST with the frozen D1 body (captured, not
      // inferred): the serialize() contract observed on the wire.
      const posts: string[] = []
      page.on('request', (request) => {
        if (isListUrl(shape, request.url()) && request.method() === 'POST') {
          posts.push(String(request.postData()))
        }
      })
      const created = page.waitForResponse(
        (response) =>
          isListUrl(shape, response.url()) &&
          response.request().method() === 'POST' &&
          response.status() === 201,
      )
      await editor.getByRole('button', { name: 'save rules' }).click()
      const createResponse = await created
      expect(createResponse.request().postData()).toBe(
        `{"name":${JSON.stringify(name)},"is_smart":true,"rules":{"logic":"ALL","conditions":[{"field":"rating","op":">=","value":60}],"limit":10,"sort":{"field":"rating","direction":"desc"}}}`,
      )
      await expect.poll(() => posts).toHaveLength(1)
      await expect(editor).toHaveCount(0)

      // The drawer's Smart section (refetch truth through the seam): the
      // stamped name at track_count 1 (the compiler's COUNT, not 4). The
      // count is asserted through the ENTRY's composite accessible name —
      // a reused harness DB carries this journey's smart playlists from
      // prior runs, so a bare '1 track' text query could match several.
      await expect(smartList(page).getByText(name, { exact: true })).toBeVisible()
      await expect(
        smartList(page).getByRole('button', { name: `${name} 1 track` }),
      ).toBeVisible()

      // Open it: the items view shows exactly 'Smart A' (90 ≥ 60).
      await openFromDrawer(page, shape, name, 1, 'smart')
      await expect(page.getByText('smart — computed membership')).toBeVisible()
      await expect(itemTitleCells(page)).toHaveText(['Smart A'])

      // --- Criterion 10: rating-driven membership, at the UI level.
      // Rate C 80, then navigate away and back — the reopened view refetches
      // from the server (never component state).
      await rateByStars(page, shape, 'Smart C', '4', 80)
      await openFromDrawer(page, shape, name, 2, 'smart')
      await expect(itemTitleCells(page)).toHaveText(['Smart A', 'Smart C']) // desc sort observed

      await rateByStars(page, shape, 'Smart A', '0.5', 10)
      await openFromDrawer(page, shape, name, 1, 'smart')
      await expect(itemTitleCells(page)).toHaveText(['Smart C'])

      // --- Criterion 12 (Edit half): the smart entry's overflow gains 'Edit
      // rules' → ONE GET /playlists/{id} → the editor is PRELOADED with the
      // stored rules (leaf + sort + limit visible).
      await region.getByRole('button', { name: `playlist actions ${name}` }).click()
      await page.getByRole('menuitem', { name: 'Edit rules' }).click()
      const editDialog = page.getByRole('dialog')
      await expect(editDialog).toBeVisible()
      const editLeaf = editDialog.locator('[data-testid="rule-leaf-row"]').first()
      await expect(editLeaf.getByRole('combobox', { name: 'rule field' })).toContainText('rating')
      await expect(editLeaf.getByRole('combobox', { name: 'rule operator' })).toContainText('>=')
      await expect(editLeaf.getByRole('spinbutton', { name: 'rule value' })).toHaveValue('60')
      await expect(editDialog.getByRole('spinbutton', { name: 'rule limit' })).toHaveValue('10')
      await expect(
        editDialog.getByRole('combobox', { name: 'rule sort field' }),
      ).toContainText('rating')
      await expect(
        editDialog.getByRole('combobox', { name: 'rule sort direction' }),
      ).toContainText('desc')

      // Change the leaf to rating >= 20 → Save → EXACTLY ONE PATCH {"rules":…}
      // (the same serialize() contract, value 20).
      const patches: string[] = []
      page.on('request', (request) => {
        if (isItemUrl(request.url()) && request.method() === 'PATCH') {
          patches.push(String(request.postData()))
        }
      })
      await editLeaf.getByRole('spinbutton', { name: 'rule value' }).fill('20')
      const patched = page.waitForResponse(
        (response) =>
          isItemUrl(response.url()) &&
          response.request().method() === 'PATCH' &&
          response.status() === 200,
      )
      await editDialog.getByRole('button', { name: 'save rules' }).click()
      const patchResponse = await patched
      expect(patchResponse.request().postData()).toBe(
        '{"rules":{"logic":"ALL","conditions":[{"field":"rating","op":">=","value":20}],"limit":10,"sort":{"field":"rating","direction":"desc"}}}',
      )
      await expect.poll(() => patches).toHaveLength(1)
      await expect(editDialog).toHaveCount(0)

      // The items view after the edit: C (80) then B (40) — A's 10 is
      // excluded (>= 20), D's 0 never was. Sort desc observed. (Fresh load:
      // server truth, not the stale two-row view.)
      await openFromDrawer(page, shape, name, 2, 'smart')
      await expect(itemTitleCells(page)).toHaveText(['Smart C', 'Smart B'])

      // --- Criterion 12 (read-only half): the static-only item ops are
      // absent, while the row right-click menu carries BOTH D6 actions.
      await expect(
        page.getByRole('main').getByRole('button', { name: /^item actions/ }),
      ).toHaveCount(0)
      await page.locator('tbody tr[data-index]').first().click({ button: 'right' })
      const rowMenu = page.getByRole('menu')
      await expect(rowMenu).toBeVisible()
      await expect(rowMenu.getByRole('menuitem', { name: 'New playlist with this track' })).toBeVisible()
      await expect(rowMenu.getByRole('menuitem', { name: 'Add to playlist…' })).toBeVisible()
    })

    // Criterion 11 (cheap, separate): the LIVE endpoint is the source — the
    // field Select equals GET /api/playlists/rule-fields's fields (read from
    // the endpoint in the test, not a literal list), and the limit input's
    // min/max are the live bounds.
    test('the field Select equals the live rule-fields catalog (11 fields, last_skipped in, mb_track_id out; limit min/max = live bounds)', async ({
      page,
    }) => {
      const catalog = (await (
        await page.request.get(`${shape.path}api/playlists/rule-fields`)
      ).json()) as {
        fields: { field: string }[]
        bounds: { min_limit: number; max_limit: number }
      }
      expect(catalog.fields).toHaveLength(11)
      expect(catalog.fields.some((f) => f.field === 'last_skipped')).toBe(true)
      expect(catalog.fields.some((f) => f.field === 'mb_track_id')).toBe(false)

      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      await playlistsRegion(page).getByRole('button', { name: 'new smart playlist' }).click()
      const editor = page.getByRole('dialog')
      await expect(editor).toBeVisible()

      const leaf = editor.locator('[data-testid="rule-leaf-row"]').first()
      await leaf.getByRole('combobox', { name: 'rule field' }).click()
      const listbox = page.getByRole('listbox')
      await expect(listbox.getByRole('option')).toHaveCount(catalog.fields.length)
      for (const entry of catalog.fields) {
        await expect(listbox.getByRole('option', { name: entry.field, exact: true })).toBeVisible()
      }
      await expect(listbox.getByRole('option', { name: 'mb_track_id', exact: true })).toHaveCount(0)
      await page.keyboard.press('Escape')

      // The limit input's min/max are the live catalog bounds (1 / 10000).
      const limit = editor.getByRole('spinbutton', { name: 'rule limit' })
      await expect(limit).toHaveAttribute('min', String(catalog.bounds.min_limit))
      await expect(limit).toHaveAttribute('max', String(catalog.bounds.max_limit))
    })
  })
}

