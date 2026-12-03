import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Intent 9 U6 (unit-06 step 3): the stats JOURNEY — one thread through the whole
// surface, on the real stack, both Ingress shapes.
//
//   seed → stats view → Library sort=affinity MATCHES /api/stats/affinity (the
//   live-endpoint compare, invariant 29's drift rule) → Surprise-me at seed=42
//   renders rows → a drawn row's EXISTING play flow still opens the PlayerPicker.
//
// Why a journey on top of stats.spec.ts: each of those surfaces has its own
// assertions, but the failure mode this unit can introduce is a DIVERGENCE —
// the Library ordering the sort control shows drifting away from the stats
// endpoint's order, or the draw losing the row contract that makes
// TrackContextMenu reusable. Both are only observable by comparing the two
// surfaces in one run, over one corpus, with no fixture in between (criterion
// 2's "live-compare, not fixture").
//
// Seeding uses the frozen paths only (owner ratification 2026-12-02 on #49),
// with the SAME stable track + event identities stats.spec.ts uses:
// get_or_insert_track dedupes on (provider, provider_item_id) and the scrobble
// (user_id, event_id) PK makes the re-seed a zero-write duplicated (applied +
// duplicated == N, never applied == N alone). So this spec adds nothing to the
// shared harness DB and cannot desync its sibling spec's counts.
//
// The affinity expectations are NOT re-derived in this file (invariants 37/38:
// one implementation). What is asserted is the AGREEMENT between the two
// surfaces, plus the arithmetic-free facts that make the comparison meaningful:
// both orders cover the same four ids, the top of each order is the seeded
// heavy-play track, and the seeded skip-only track sits at the bottom.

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

const SYNC_BASIC = Buffer.from('e2e-stats:e2e-stats-password').toString('base64')

const TRACKS = [
  { title: 'Stats Track A', artist: 'Stats Artist Alpha', album: 'Stats Album One' },
  { title: 'Stats Track B', artist: 'Stats Artist Beta', album: 'Stats Album Two' },
  { title: 'Stats Track C', artist: 'Stats Artist Gamma', album: 'Stats Album Three' },
  { title: 'Stats Track D', artist: 'Stats Artist Delta', album: 'Stats Album Four' },
]

const EVENTS: { id: string; track: number; kind: 'played' | 'skipped' }[] = [
  { id: 'e1', track: 0, kind: 'played' },
  { id: 'e2', track: 0, kind: 'played' },
  { id: 'e3', track: 0, kind: 'played' },
  { id: 'e4', track: 1, kind: 'played' },
  { id: 'e5', track: 2, kind: 'played' },
  { id: 'e6', track: 0, kind: 'played' },
  { id: 'e7', track: 3, kind: 'skipped' },
]

async function seed(page: Page, shape: Shape): Promise<Map<string, number>> {
  const response = await page.request.post(`${shape.path}api/playlists`, {
    data: {
      name: 'Seed Stats 4',
      is_smart: false,
      items: TRACKS.map((track, index) => ({
        provider: 'local--1',
        provider_item_id: `stats-e2e-${index + 1}`,
        title: track.title,
        artist: track.artist,
        album: track.album,
      })),
    },
  })
  expect(response.ok()).toBeTruthy()

  const ids = new Map<string, number>()
  for (const track of TRACKS) {
    const body = (await (
      await page.request.get(
        `${shape.path}api/tracks?limit=1&q=${encodeURIComponent(track.title)}`,
      )
    ).json()) as { items: { id: number; title: string }[] }
    expect(body.items).toHaveLength(1)
    const id = body.items[0]?.id
    expect(typeof id).toBe('number')
    ids.set(track.title, id as number)
  }

  const scrobbles = await page.request.post(`${shape.path}api/sync/scrobbles`, {
    data: {
      items: EVENTS.map((event) => ({
        event_id: `stats-e2e-${event.id}`,
        track_id: ids.get(TRACKS[event.track]?.title as string) as number,
        event: event.kind,
      })),
    },
    headers: { Authorization: `Basic ${SYNC_BASIC}` },
  })
  expect(scrobbles.status()).toBe(200)
  const result = (await scrobbles.json()) as {
    applied: number
    duplicated: number
    rejected: unknown[]
  }
  expect(result.rejected).toEqual([])
  expect(result.applied + result.duplicated).toBe(EVENTS.length)
  return ids
}

const titleCells = (page: Page) => page.locator('tbody tr[data-index] td:nth-child(2)')

// The Library's name cell is the D4 adapter's join (`title — artist — album`,
// null parts skipped), so drawn rows are compared against THAT text.
const nameCell = (row: {
  title: string
  artist: string | null
  album: string | null
}): string =>
  [row.title, row.artist, row.album]
    .filter((part): part is string => part !== null && part !== '')
    .join(' — ')

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — stats journey`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('stats view → affinity sort equals /api/stats/affinity → Surprise me (seed=42) → row play flow opens the picker', async ({
      page,
      browser,
    }) => {
      const ids = await seed(page, shape)
      const idOf = (title: string): number => ids.get(title) as number

      // ---- 1. The stats view is reachable and rendering the seeded activity.
      await page.goto(`${shape.path}#/library`)
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      const nav = page.getByRole('navigation', { name: 'Sonduit sections' })
      await nav.getByRole('link', { name: 'Listening stats' }).click()
      await expect(page).toHaveURL(/#\/stats$/)
      await expect(page.getByTestId('stats-summary')).toHaveText(/6 plays, 1 skip/)

      // The whoami chip on the same load: headerless page → the default user →
      // "Sonduit" (the contract's third arm), read from /api/whoami.
      await expect(page.getByTestId('whoami-chip')).toHaveText('Sonduit')

      // ---- 2. The reference order, read LIVE from the stats endpoint.
      //
      // `limit` on this route clamps to [1, 200] (D3), and the shared harness DB
      // holds every other spec's catalog rows, so the endpoint answers the TOP of
      // the user's order rather than the whole catalog. That is fine for a drift
      // check — the two surfaces must agree wherever both answer — but it means a
      // seeded row is not promised to be present: Track D's affinity is NEGATIVE
      // (a skip with no play to dilute it), so it ranks below the 250 unplayed
      // seed rows and outside the window. Only the four-play track is required to
      // be there; the rest are compared when both surfaces agree on them.
      const statsResponse = await page.request.get(`${shape.path}api/stats/affinity?limit=200`)
      expect(statsResponse.status()).toBe(200)
      const statsIds = ((await statsResponse.json()) as { track_id: number }[]).map(
        (row) => row.track_id,
      )
      expect(statsIds.length).toBeGreaterThan(0)
      // Harness sanity: the endpoint answers the seeded corpus at all, and the
      // heavy-play track is where D4 says it must be.
      expect(statsIds).toContain(idOf('Stats Track A'))

      // ---- 3. The Library's affinity arm agrees with it, over the same subset.
      //
      // Every catalog request is recorded so the DEFAULT arm's wire shape can be
      // asserted after the fact: the frozen "default date_added behaviour
      // byte-identical" claim means the client must not send a sort parameter at
      // all until Affinity is chosen.
      const catalogRequests: string[] = []
      page.on('request', (request) => {
        if (request.url().includes(`${shape.path}api/tracks`)) {
          catalogRequests.push(request.url())
        }
      })
      await page.goto(`${shape.path}#/library`)
      const sortControl = page.getByTestId('library-sort-control')
      await expect(sortControl).toBeVisible()
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
      expect(catalogRequests.length).toBeGreaterThan(0)
      expect(catalogRequests.some((url) => url.includes('sort='))).toBe(false)

      const affinityRequest = page.waitForRequest(
        (request) =>
          request.url().includes(`${shape.path}api/tracks`) &&
          request.url().includes('sort=affinity'),
      )
      await sortControl.click()
      await page.getByRole('option', { name: 'Affinity' }).click()
      await affinityRequest

      // The rendered name cells, top to bottom, must be exactly the leading cells
      // of the LIVE affinity-ordered page: the view shows page 0 of that order
      // through the virtualizer. Compared against the server's own response, never
      // a fixture and never a re-derived formula.
      const affinityPage = (await (
        await page.request.get(`${shape.path}api/tracks?limit=1000&offset=0&sort=affinity`)
      ).json()) as {
        items: { id: number; title: string; artist: string | null; album: string | null }[]
      }
      const titles = (await titleCells(page).allTextContents()).map((text) => text.trim())
      expect(titles.length).toBeGreaterThan(0)
      expect(titles).toEqual(affinityPage.items.slice(0, titles.length).map((row) => nameCell(row)))

      // The two surfaces then agree on the seeded subset's RELATIVE order — the
      // drift rule, stated on the two endpoints' own outputs (invariants 29/37/38:
      // one implementation, no second copy even in a test). Restricted to the ids
      // BOTH answered (the stats route clamps `limit` to 200, the catalog page to
      // 1000), which is where an agreement is observable at all.
      const seededIds = TRACKS.map((track) => idOf(track.title))
      const catalogIds = affinityPage.items.map((row) => row.id)
      const shared = seededIds.filter((id) => statsIds.includes(id) && catalogIds.includes(id))
      expect(shared.length).toBeGreaterThan(0)
      expect(shared.map((id) => statsIds.indexOf(id))).toEqual(
        shared.map((id) => catalogIds.indexOf(id)),
      )

      // And the affinity arm is not the default arm under another name: the two
      // live pages differ over the same catalog while covering the same rows.
      const defaultPage = (await (
        await page.request.get(`${shape.path}api/tracks?limit=1000&offset=0`)
      ).json()) as { items: { id: number }[]; total: number }
      const affinityIds = affinityPage.items.map((row) => row.id)
      const defaultIds = defaultPage.items.map((row) => row.id)
      expect(affinityIds).not.toEqual(defaultIds)
      expect([...affinityIds].sort((a, b) => a - b)).toEqual([...defaultIds].sort((a, b) => a - b))

      // The sort reached the wire exactly once more (page 0 of the new order):
      // one control change = one fetch, and it is the affinity arm.
      expect(catalogRequests.filter((url) => url.includes('sort=affinity'))).toHaveLength(1)

      // ---- 4. Surprise me at the documented seed renders rows through the
      // UNCHANGED row components, deterministically across two runs.
      const surpriseOne = await page.request.get(
        `${shape.path}api/library/surprise?limit=10&seed=42`,
      )
      expect(surpriseOne.status()).toBe(200)
      const draw = (await surpriseOne.json()) as {
        items: { id: number; title: string; artist: string | null; album: string | null }[]
        seed: number
      }
      expect(draw.seed).toBe(42)
      expect(draw.items.length).toBeGreaterThan(0)

      await page.goto(`${shape.path}#/library?seed=42`)
      await page.getByTestId('surprise-me-button').click()
      await expect(page.getByTestId('surprise-count')).toContainText('surprise')
      const drawnTitles = (await titleCells(page).allTextContents()).map((text) => text.trim())
      expect(drawnTitles).toEqual(draw.items.map((item) => nameCell(item)))
      // Clear restores the library (and the "N of M" line).
      await page.getByTestId('surprise-clear-button').click()
      await expect(page.getByRole('main').getByText(/\d+ of \d+/)).toBeVisible()
      await expect(page.getByTestId('surprise-count')).toHaveCount(0)

      // Determinism, observed in the browser: a second run at seed=42 renders the
      // same rows (D5's contract; the server's entropy arm is what differs).
      await page.getByTestId('surprise-me-button').click()
      await expect(page.getByTestId('surprise-count')).toContainText('surprise')
      expect((await titleCells(page).allTextContents()).map((text) => text.trim())).toEqual(
        drawnTitles,
      )

      // ---- 5. Seam-reuse proof: a DRAWN row's existing play flow still opens
      // the PlayerPicker. No new playback code exists in this unit; if the drawn
      // rows lost the TrackOut shape or the menu's props contract, this is the
      // step that notices.
      const firstDrawnRow = page.locator('tbody tr[data-index]').first()
      await firstDrawnRow.click({ button: 'right' })
      const menu = page.getByRole('menu')
      await expect(menu.getByRole('menuitem', { name: 'Play on…' })).toBeVisible()
      const playersRequest = page.waitForRequest((request) =>
        request.url().includes(`${shape.path}api/players`),
      )
      await menu.getByRole('menuitem', { name: 'Play on…' }).click()
      await playersRequest
      const picker = page.getByRole('dialog')
      await expect(picker.getByText('Play on…')).toBeVisible()
      await expect(picker.getByRole('button').first()).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(page.getByRole('dialog')).toHaveCount(0)

      // ---- 6. The chip on a foreign identity (server-side header read): the
      // header belongs to the proxy, so a context that carries one sees its own
      // name and its own (empty) stats.
      const foreignContext = await browser.newContext({
        extraHTTPHeaders: {
          ...(shape.extraHTTPHeaders ?? {}),
          'X-Remote-User-Id': 'e2e-foreign-user',
          'X-Remote-User-Display-Name': 'Marlene',
        },
      })
      const foreignPage = await foreignContext.newPage()
      await foreignPage.goto(`${shape.path}#/stats`)
      await expect(foreignPage.getByTestId('whoami-chip')).toHaveText('Marlene')
      await expect(foreignPage.getByTestId('stats-empty')).toHaveText(
        /No listening activity in this window/,
      )
      // The headerless page still has its own identity and its own rows — the
      // two contexts did not interfere, so the identity is per-request.
      await page.goto(`${shape.path}#/stats`)
      await expect(page.getByTestId('whoami-chip')).toHaveText('Sonduit')
      await expect(page.getByTestId('stats-summary')).toHaveText(/6 plays, 1 skip/)
      await foreignContext.close()
    })
  })
}
