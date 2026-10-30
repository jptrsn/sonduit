import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 2, criterion 4 (e2e half): the Library view over GET
// /api/tracks — one POST /playlists with 250 generated items seeds the
// catalog through the frozen trigger-(a) lazy indexing; fresh navigation to
// #/library shows 200 rows + "200 of 253" (250 own + 3 stable foreign rows
// re-seeded for order-independence — see seedLibrary); scrolling the virtual
// scroller to the bottom loads the remaining 53 ("253 of 253"); the library
// search field (300 ms debounce) drives the server-side q (the LIKE
// semantics — every visible title contains "Track 1", and "Track 1" itself
// is present). Mirrors app-shell.spec's two-shape pattern (bare + Ingress
// prefix).
//
// Shared harness DB (workers: 1): the seed PERSISTS — provider_item_ids are
// fixed ("seed-N", plus the 3 context-menu.spec identities) so
// get_or_insert_track makes re-seeding idempotent, and this spec pins no
// totals outside its own seeded counts + those 3 foreign rows.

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

async function seedLibrary(page: Page, shape: Shape): Promise<void> {
  // context-menu.spec (earlier alphabetically on the shared harness DB)
  // indexes three stable catalog rows through the same frozen journey: the
  // browse fixture's Midnight City (local--1/f-1) and its two 'Ctx Target'
  // seeds. Re-seeding the identical identities here (get_or_insert_track
  // dedupes on (provider, provider_item_id)) pins the catalog total at 253
  // for THIS spec regardless of whether context-menu.spec ran before it —
  // so the exact "N of M" assertions below hold in isolation AND in-suite.
  const foreign = await page.request.post(`${shape.path}api/playlists`, {
    data: {
      name: `Seed Foreign 3 ${shape.name}`,
      is_smart: false,
      items: [
        { provider: 'local--1', provider_item_id: 'f-1', title: 'Midnight City' },
        { provider: 'local--1', provider_item_id: 'ctx-target-bare', title: 'Ctx Target bare' },
        {
          provider: 'local--1',
          provider_item_id: 'ctx-target-prefixed',
          title: 'Ctx Target prefixed',
        },
      ],
    },
  })
  expect(foreign.ok()).toBeTruthy()

  const items = Array.from({ length: 250 }, (_, i) => ({
    provider: 'local--1',
    provider_item_id: `seed-${i + 1}`,
    title: `Track ${i + 1}`,
  }))
  const response = await page.request.post(`${shape.path}api/playlists`, {
    data: { name: 'Seed Lib 250', is_smart: false, items },
  })
  expect(response.ok()).toBeTruthy()
}

const titleCells = (page: Page) => page.locator('tbody tr[data-index] td:nth-child(2)')

// Every windowed row's title is a seeded "Track N" containing "Track 1"
// (the LIKE semantics: Track 1, Track 10–19, Track 100–199).
async function expectAllVisibleTitlesMatchTrack1(page: Page): Promise<void> {
  await expect
    .poll(async () => {
      const cells = await titleCells(page).allTextContents()
      return cells.length > 0 && cells.every((text) => /^Track 1\d*$/.test(text.trim()))
    })
    .toBe(true)
}

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — library`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('250-item seed (+3 stable foreign rows) → fresh #/library shows 200 + "200 of 253", scroll loads 253, search filters server-side', async ({
      page,
    }) => {
      await seedLibrary(page, shape)

      // Fresh navigation (full document load) straight at the library route.
      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder shares
      // <title>Sonduit</title> — the SPA must be what is served.
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      const header = page.getByRole('main').getByText(/\d+ of \d+/)
      await expect(header).toHaveText('200 of 253')
      // Virtualized: only the visible window (+overscan) is in the DOM.
      expect(await page.locator('tbody tr[data-index]').count()).toBeLessThan(100)

      // Scroll the virtual scroller to the bottom → the offset=200 page.
      const scroller = page.getByTestId('virtual-scroll')
      const secondPage = page.waitForResponse(
        (response) => response.url().includes('/api/tracks') && response.url().includes('offset=200'),
      )
      await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
      await secondPage
      await expect(header).toHaveText('253 of 253')

      // Server-side search (300 ms debounce): every visible row matches
      // /Track 1/ and "Track 1" itself is present. Back to the top first,
      // then the bottom (date_added DESC puts "Track 1" last).
      await scroller.evaluate((el) => el.scrollTo(0, 0))
      const searched = page.waitForResponse((response) =>
        response.url().includes('/api/tracks') && response.url().includes('q=Track%201'),
      )
      await page.getByRole('textbox', { name: 'library search' }).fill('Track 1')
      await searched
      await expectAllVisibleTitlesMatchTrack1(page)

      await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
      await expect(page.getByText('Track 1', { exact: true })).toBeVisible()
      await expectAllVisibleTitlesMatchTrack1(page)
    })
  })
}

// Unit-05 criterion 2 (e2e half, deferred from step 2 — built in step 3):
// the (b)-trigger persistence proof. This spec SEEDS ITS OWN ROW (a uniquely
// titled track through the frozen trigger-(a) one-POST journey) so it is
// fresh-unrated in every run — clicking an already-checked star would fire
// no change event and no PUT (observed when both shapes shared a row the
// first shape had rated). Rate the FIRST row (asserted to be the probe) 3.5
// stars → exactly one PUT /api/tracks/{id}/rating {"rating":70}; the row
// shows 3.5; RELOAD → the row (matched by its seeded title) still shows 3.5
// — the default user's user_ratings row read back through GET /api/tracks.
// (Checked-radio value is the observable: MUI's Rating DOM carries no
// aria-valuenow — same substrate note as RatingStars.test.tsx. The click is
// dispatched ON the 3.5 radio input: a star's half/full radios are both 1×1
// visually-hidden at the label origin, so a real pointer click cannot
// separate 3.0 from 3.5 — the browser hit-test resolves to one of them
// (observed: a pointer click landed on the 3.0 sibling → {"rating":60}).
// input.click() is exactly the activation path React's onChange listens to,
// the same path RatingStars.test drives under jsdom.)
for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — rating persistence`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('rate the first row 3.5 → reload → still 3.5 (user_ratings via GET /api/tracks)', async ({
      page,
    }) => {
      // Fresh, never-rated probe row (unique titles per run → the DB
      // accumulation across runs cannot collide or carry a rating).
      const stamp = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      const probeTitle = `Rating Probe ${shape.name} ${stamp}`
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name: `Seed ${probeTitle}`,
          is_smart: false,
          items: [
            {
              provider: 'local--1',
              provider_item_id: `rating-probe-${shape.name}-${stamp}`,
              title: probeTitle,
            },
          ],
        },
      })
      expect(seed.ok()).toBeTruthy()

      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()

      // The harness SEES the known-present row (AGENTS.md two-claim rule):
      // the probe has the newest date_added → it is the first row.
      const firstRow = page.locator('tbody tr[data-index]').first()
      await expect(firstRow).toBeVisible()
      await expect(firstRow.locator('td:nth-child(2)')).toHaveText(probeTitle)
      const row = page
        .locator('tbody tr[data-index]')
        .filter({ has: page.getByText(probeTitle, { exact: true }) })
      await expect(row).toHaveCount(1)

      const puts: string[] = []
      page.on('response', (response) => {
        if (
          /\/api\/tracks\/\d+\/rating$/.test(response.url()) &&
          response.request().method() === 'PUT'
        ) {
          puts.push(String(response.request().postData()))
        }
      })
      const putRating = page.waitForResponse(
        (response) =>
          /\/api\/tracks\/\d+\/rating$/.test(response.url()) &&
          response.request().method() === 'PUT',
      )
      await row
        .getByRole('radio', { name: '3.5 Stars' })
        .evaluate((el) => (el as HTMLInputElement).click())
      const put = await putRating
      expect(put.request().postData()).toBe('{"rating":70}')
      expect(put.status()).toBe(200)
      await expect.poll(() => puts).toEqual(['{"rating":70}'])

      // The row shows 3.5 (the half-star the user clicked, 70/20).
      await expect(row.locator('input[type="radio"][value="3.5"]:checked')).toHaveCount(1)

      // Persistence is the observation: a full reload re-reads the rows
      // from GET /api/tracks (the user_ratings join), no local state.
      await page.reload()
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
      const reloadedRow = page
        .locator('tbody tr[data-index]')
        .filter({ has: page.getByText(probeTitle, { exact: true }) })
      await expect(reloadedRow).toHaveCount(1)
      await expect(reloadedRow.locator('input[type="radio"][value="3.5"]:checked')).toHaveCount(1)
    })
  })
}
