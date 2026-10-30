import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 2, criterion 4 (e2e half): the Library view over GET
// /api/tracks — one POST /playlists with 250 generated items seeds the
// catalog through the frozen trigger-(a) lazy indexing; fresh navigation to
// #/library shows 200 rows + "200 of 250"; scrolling the virtual scroller
// to the bottom loads the remaining 50 ("250 of 250"); the library search
// field (300 ms debounce) drives the server-side q (the LIKE semantics —
// every visible title contains "Track 1", and "Track 1" itself is present).
// Mirrors app-shell.spec's two-shape pattern (bare + Ingress prefix).
//
// Shared harness DB (workers: 1): the seed PERSISTS — provider_item_ids are
// fixed ("seed-N") so get_or_insert_track makes re-seeding idempotent, and
// this spec pins no totals outside its own seeded counts.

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

    test('250-item seed → fresh #/library shows 200 + "200 of 250", scroll loads 250, search filters server-side', async ({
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
      await expect(header).toHaveText('200 of 250')
      // Virtualized: only the visible window (+overscan) is in the DOM.
      expect(await page.locator('tbody tr[data-index]').count()).toBeLessThan(100)

      // Scroll the virtual scroller to the bottom → the offset=200 page.
      const scroller = page.getByTestId('virtual-scroll')
      const secondPage = page.waitForResponse(
        (response) => response.url().includes('/api/tracks') && response.url().includes('offset=200'),
      )
      await scroller.evaluate((el) => el.scrollTo(0, el.scrollHeight))
      await secondPage
      await expect(header).toHaveText('250 of 250')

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
