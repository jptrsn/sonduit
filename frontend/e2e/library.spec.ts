import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 2, criterion 4 (e2e half): the Library view over GET
// /api/tracks — one POST /playlists with 250 generated items seeds the
// catalog through the frozen trigger-(a) lazy indexing; fresh navigation to
// #/library shows 200 rows + "200 of <total>" — the total is DERIVED from
// GET /api/tracks?limit=1 after seeding (250 own + the stable foreign
// rows: 3 context-menu.spec identities + 2 rating probes, all re-seeded by
// seedLibrary; nothing hardcoded, so a reused harness server's stable
// seeds can never desync it — invariant 28's e2e discipline); scrolling
// the virtual
// scroller to the bottom loads the rest ("<total> of <total>"); the library
// search field (300 ms debounce) drives the server-side q (the LIKE
// semantics — every visible title contains "Track 1", and "Track 1" itself
// is present). Mirrors app-shell.spec's two-shape pattern (bare + Ingress
// prefix).
//
// Shared harness DB (workers: 1): the seed PERSISTS — provider_item_ids
// are fixed ("seed-N" + the stable foreign identities) so
// get_or_insert_track makes re-seeding idempotent, and this spec pins no
// totals outside what it derives from the server.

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
  // seeds; the rating-persistence journey below uses the two stable
  // 'Rating Probe' rows. Re-seeding the identical identities here
  // (get_or_insert_track dedupes on (provider, provider_item_id)) keeps
  // this spec self-sufficient in isolation; the exact "N of M" assertions
  // derive the total from GET /api/tracks rather than hardcoding it
  // (invariant 28's e2e discipline).
  const foreign = await page.request.post(`${shape.path}api/playlists`, {
    data: {
      name: `Seed Foreign 5 ${shape.name}`,
      is_smart: false,
      items: [
        { provider: 'local--1', provider_item_id: 'f-1', title: 'Midnight City' },
        { provider: 'local--1', provider_item_id: 'ctx-target-bare', title: 'Ctx Target bare' },
        {
          provider: 'local--1',
          provider_item_id: 'ctx-target-prefixed',
          title: 'Ctx Target prefixed',
        },
        { provider: 'local--1', provider_item_id: 'rating-probe-bare', title: 'Rating Probe bare' },
        {
          provider: 'local--1',
          provider_item_id: 'rating-probe-prefixed',
          title: 'Rating Probe prefixed',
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

    test('250-item seed (+stable foreign rows) → fresh #/library shows 200 + "200 of <total>", scroll loads all, search filters server-side', async ({
      page,
    }) => {
      await seedLibrary(page, shape)

      // The expected total is DERIVED from the server (not a spec-run-order
      // hardcoded number): every spec's seeds use stable track identities
      // (invariant 28), so a reused harness server's catalog is exactly
      // what GET /api/tracks reports — and it cannot have grown between
      // this call and the assertions below (no spec inserts concurrently;
      // workers: 1).
      const listBody = (await (
        await page.request.get(`${shape.path}api/tracks?limit=1`)
      ).json()) as { total: number }
      const total = listBody.total
      expect(total).toBeGreaterThanOrEqual(255) // 250 own + 5 foreign re-seeded

      // Fresh navigation (full document load) straight at the library route.
      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder shares
      // <title>Sonduit</title> — the SPA must be what is served.
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)

      const header = page.getByRole('main').getByText(/\d+ of \d+/)
      await expect(header).toHaveText(`200 of ${total}`)
      // Virtualized: only the visible window (+overscan) is in the DOM.
      expect(await page.locator('tbody tr[data-index]').count()).toBeLessThan(100)

      // Scroll the virtual scroller to the bottom → the offset=200 page.
      const scroller = page.getByTestId('virtual-scroll')
      const secondPage = page.waitForResponse(
        (response) => response.url().includes('/api/tracks') && response.url().includes('offset=200'),
      )
      await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
      await secondPage
      await expect(header).toHaveText(`${total} of ${total}`)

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
// the (b)-trigger persistence proof. This spec SEEDS ITS OWN ROW through
// the frozen trigger-(a) one-POST journey with a STABLE identity
// (invariant 28: a reused harness server's catalog must not grow run over
// run). The rating itself is RESET to 0 (the unrated value) through the
// frozen PUT before the click — clicking an already-checked star fires no
// change event and no PUT (observed when both shapes shared a row the
// first shape had rated). The row is located by SERVER-SIDE SEARCH, not a
// first-row claim: under a reused DB the probe's date_added position is
// inherited from the first insertion run, so any ordering assumption
// breaks on run 2. Rate it 3.5 stars → exactly one PUT
// /api/tracks/{id}/rating {"rating":70}; the row shows 3.5; RELOAD + re-
// search → the row still shows 3.5 — the default user's user_ratings row
// read back through GET /api/tracks.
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

    test('rate the probe row 3.5 → reload → still 3.5 (user_ratings via GET /api/tracks)', async ({
      page,
    }) => {
      // Stable probe identity (seedLibrary re-seeds the same two): never
      // grows the catalog, never collides across runs.
      const probeTitle = `Rating Probe ${shape.name}`
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name: `Seed ${probeTitle}`,
          is_smart: false,
          items: [
            {
              provider: 'local--1',
              provider_item_id: `rating-probe-${shape.name}`,
              title: probeTitle,
            },
          ],
        },
      })
      expect(seed.ok()).toBeTruthy()

      // Deterministic pre-state: PUT {"rating":0} through the frozen
      // contract (0 = unrated), so a prior run's rating cannot suppress the
      // change event when 3.5 is clicked.
      const probe = (await (
        await page.request.get(
          `${shape.path}api/tracks?limit=1&q=${encodeURIComponent(probeTitle)}`,
        )
      ).json()) as { items: { id: number }[] }
      expect(probe.items).toHaveLength(1)
      const reset = await page.request.put(
        `${shape.path}api/tracks/${probe.items[0]?.id}/rating`,
        { data: { rating: 0 } },
      )
      expect(reset.ok()).toBeTruthy()

      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()

      // The harness SEES the known-present row (AGENTS.md two-claim rule):
      // the server-side search filters the list to exactly the probe, so
      // the row is reliably in the virtualized window.
      await page.getByRole('textbox', { name: 'library search' }).fill(probeTitle)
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
      // from GET /api/tracks (the user_ratings join), no local state. The
      // search must be re-applied — it is component state, not URL state —
      // and with the now-STABLE probe identity its date_added position is
      // inherited from the first insertion run, so the filter (not the
      // virtualized window) is what puts the row on screen.
      await page.reload()
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
      await page.getByRole('textbox', { name: 'library search' }).fill(probeTitle)
      const reloadedRow = page
        .locator('tbody tr[data-index]')
        .filter({ has: page.getByText(probeTitle, { exact: true }) })
      await expect(reloadedRow).toHaveCount(1)
      await expect(reloadedRow.locator('input[type="radio"][value="3.5"]:checked')).toHaveCount(1)
    })
  })
}
