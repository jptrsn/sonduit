import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Intent 9 U5 (unit-05 step 3): the Listening stats view on the harness,
// both Ingress shapes. Seeding uses the FROZEN paths only (owner ratificat
// ion 2026-12-02 on #49):
//
//   * tracks — the one-POST static playlist journey (the frozen trigger-(a)
//     lazy indexing), with STABLE provider_item_ids so a reuse-server
//     re-seed is a get_or_insert_track no-op (invariant 28's e2e discipline:
//     the shared DB's catalog never grows);
//   * history — POST /api/sync/scrobbles with Basic auth (invariant 33: the
//     identity IS the bootstrapped credential row, which start-e2e.mjs now
//     carries via SUBSONIC_* env so app/main.py's production bootstrapper
//     writes it for `default` — no backend change, no dev seeding route,
//     invariant 36's three writers untouched). The event_ids are STABLE, so
//     the (user_id, event_id) PK dedup IS the cleanup: a re-seed against a
//     reused server answers zero applied / all duplicated. The assertion is
//     therefore applied + duplicated == N — NEVER applied == N alone.
//
// The page itself runs headerless → resolve_user_id(None) = `default` sees
// the rows; cross-user isolation (what these endpoints exist to provide) is
// observed with one context sending X-Remote-User-Id: e2e-foreign-user —
// that context gets the empty state while the headerless one has content.
//
// Window switch: occurred_at is server-stamped now_utc() (invariant 16), so
// every seeded row sits inside EVERY window; this spec pins the refetch
// REQUEST SHAPE (the chosen `days` param) plus the render, and per-window
// count deltas stay pinned by backend tests/test_stats_api.py (U3).
//
// The seeded rows are this spec's own stable identities and no other spec
// writes playback_history (no other scrobble/sync caller exists in e2e), so
// the exact counts below are run-order- and reuse-safe.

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

// The bootstrapped harness credential (start-e2e.mjs's SUBSONIC_* env). The
// row's user_id is `default` — the page's headerless identity — so scrobbles
// posted with these credentials land exactly where the page reads.
const SYNC_BASIC = Buffer.from('e2e-stats:e2e-stats-password').toString('base64')

const pathname = (url: string): string => new URL(url).pathname
const isSummaryUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/stats/summary`
const isHistoryUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/stats/history`

interface SeedTrack {
  title: string
  artist: string
  album: string
}

// Four stable tracks, one artist AND one album each. The one-to-one mapping
// is deliberate: app/db/history.py groups top_albums by (album, artist), so
// reusing an album name across artists would render two same-named rows and
// blur the assertion. Plays are distributed so every shape the view promises
// is pinned by the numbers themselves: one clear top track/artist/album (A,
// 4 plays), two tied single-play rows (B, C), and a skip (D) that must NOT
// rank anywhere.
const TRACKS: SeedTrack[] = [
  { title: 'Stats Track A', artist: 'Stats Artist Alpha', album: 'Stats Album One' },
  { title: 'Stats Track B', artist: 'Stats Artist Beta', album: 'Stats Album Two' },
  { title: 'Stats Track C', artist: 'Stats Artist Gamma', album: 'Stats Album Three' },
  { title: 'Stats Track D', artist: 'Stats Artist Delta', album: 'Stats Album Four' },
]

// event_id → (track index, kind). Stable ids: the dedup IS the cleanup.
const EVENTS: { id: string; track: number; kind: 'played' | 'skipped' }[] = [
  { id: 'e1', track: 0, kind: 'played' },
  { id: 'e2', track: 0, kind: 'played' },
  { id: 'e3', track: 0, kind: 'played' },
  { id: 'e4', track: 1, kind: 'played' },
  { id: 'e5', track: 2, kind: 'played' },
  { id: 'e6', track: 0, kind: 'played' },
  { id: 'e7', track: 3, kind: 'skipped' },
]

async function seedTracks(page: Page, shape: Shape): Promise<Map<string, number>> {
  // Frozen one-POST static journey (the (a)-trigger lazy indexing), stable
  // track identities shared by BOTH shapes (get_or_insert_track dedupes on
  // (provider, provider_item_id)), so exactly one row per title exists in
  // the shared DB and the q= lookups below answer a single item on every
  // run and reuse. The playlist name follows the harness's seed convention
  // (a new playlist row per run is Seed Lib 250's pre-existing behaviour;
  // the TRACKS dedupe and the DB never grows).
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
    ids.set(track.title, body.items[0]?.id as number)
  }
  return ids
}

async function seedHistory(page: Page, shape: Shape, ids: Map<string, number>): Promise<void> {
  const items = EVENTS.map((event) => ({
    event_id: `stats-e2e-${event.id}`,
    track_id: ids.get(TRACKS[event.track]?.title as string) as number,
    event: event.kind,
  }))
  const response = await page.request.post(`${shape.path}api/sync/scrobbles`, {
    data: { items },
    headers: { Authorization: `Basic ${SYNC_BASIC}` },
  })
  expect(response.status()).toBe(200)
  const result = (await response.json()) as {
    applied: number
    duplicated: number
    rejected: { event_id: string; error: string }[]
  }
  expect(result.rejected).toEqual([])
  // THE pin (frozen): applied + duplicated == N, never applied == N alone.
  // The event_ids are shared across shapes AND runs, so exactly one seed
  // ever applies (7 applied on a fresh harness DB) and every later call —
  // the second shape, a reuse-server re-run — is a zero-write duplicated.
  // `default`'s history is therefore exactly these 7 rows on every test of
  // every shape: the exact counts asserted below are run-order-safe.
  expect(result.applied + result.duplicated).toBe(EVENTS.length)
}

// The drawer journey: fresh document load, then the SECTIONS-family drawer
// item (invariant 1's FR-1.1 surface) — the route is never visited by URL,
// so the drawer entry itself is what is exercised.
async function openStatsViaDrawer(page: Page, shape: Shape): Promise<void> {
  await page.goto(`${shape.path}#/library`)
  await expect(page).toHaveTitle('Sonduit')
  // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder shares
  // <title>Sonduit</title> — the SPA must be what is served.
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
  const nav = page.getByRole('navigation', { name: 'Sonduit sections' })
  await expect(nav.getByRole('link', { name: 'Library' })).toBeVisible()
  await nav.getByRole('link', { name: 'Listening stats' }).click()
  await expect(page).toHaveURL(/#\/stats$/)
  await expect(page.getByRole('banner').getByRole('heading', { name: 'Listening stats' })).toBeVisible()
}

const barValues = (page: Page, testId: string) =>
  page.locator(`[data-testid="${testId}"] [role="progressbar"]`)

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — stats`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('drawer → top lists + history render, bars normalized, window switch pins days, foreign user sees empty', async ({
      page,
      browser,
    }) => {
      const ids = await seedTracks(page, shape)
      await seedHistory(page, shape, ids)

      // The frozen gate on the sync surface stays frozen: an unauthenticated
      // seed is refused (invariant 33 — the credential row is the identity).
      const refused = await page.request.post(`${shape.path}api/sync/scrobbles`, {
        data: { items: [] },
      })
      expect(refused.status()).toBe(401)

      await openStatsViaDrawer(page, shape)

      // --- Counts + the three top-lists (own seeded rows only; plays for
      // `default` are exactly these events — no other e2e spec writes
      // playback_history). Track A: 4 plays; B and C: 1 each; the skip (D)
      // never ranks in any list. With the one-to-one artist/album fixture the
      // three lists carry the same shape: 4 / 1 / 1. The summary line
      // renders the server's window_days + counts.
      await expect(page.getByTestId('stats-summary')).toHaveText(
        /30 days — 6 plays, 1 skip/,
      )

      const artists = page.getByTestId('stats-top-artists')
      await expect(artists.getByText('Stats Artist Alpha')).toBeVisible()
      await expect(artists.getByText('Stats Artist Beta')).toBeVisible()
      await expect(artists.getByText('Stats Artist Gamma')).toBeVisible()
      // The skip never ranks: Delta (whose only event is a skip) appears in
      // no top-list.
      await expect(artists.getByText('Stats Artist Delta')).toHaveCount(0)
      // Row order + counts as rendered (name + count, per the contract). The
      // count cell is its own testid — asserting the ORDERED counts pins the
      // order the names above appear in (COUNT DESC, name ASC server-side:
      // app/db/history.py's top-list SQL).
      await expect(artists.getByTestId('stats-top-artists-count')).toHaveText(['4', '1', '1'])

      const albums = page.getByTestId('stats-top-albums')
      await expect(albums.getByText('Stats Album One')).toBeVisible()
      await expect(albums.getByText('Stats Album Two')).toBeVisible()
      await expect(albums.getByText('Stats Album Three')).toBeVisible()
      await expect(albums.getByText('Stats Album Four')).toHaveCount(0)
      await expect(albums.getByTestId('stats-top-albums-count')).toHaveText(['4', '1', '1'])

      const tracks = page.getByTestId('stats-top-tracks')
      await expect(tracks.getByText('Stats Track A')).toBeVisible()
      await expect(tracks.getByText('Stats Track B')).toBeVisible()
      await expect(tracks.getByText('Stats Track C')).toBeVisible()
      await expect(tracks.getByText('Stats Track D')).toHaveCount(0)
      await expect(tracks.getByTestId('stats-top-tracks-count')).toHaveText(['4', '1', '1'])

      // --- Bar normalization: each list's first (max) bar is exactly 100 and
      // the tied single-play rows read the exact normalized value 1/4 → 25.
      for (const testId of ['stats-top-artists', 'stats-top-albums', 'stats-top-tracks']) {
        await expect(barValues(page, testId).first()).toHaveAttribute('aria-valuenow', '100')
        await expect(barValues(page, testId).nth(1)).toHaveAttribute('aria-valuenow', '25')
        await expect(barValues(page, testId).nth(2)).toHaveAttribute('aria-valuenow', '25')
      }

      // --- History: most-recent-first is the server's order (occurred_at
      // DESC, id DESC) — the reverse of the batch order, verbatim. The skip
      // is the newest row; the relative-time cell renders an arm of the
      // formatter (exact arms pinned in format.test.ts; a reused-server run
      // may be hours old, so the ARM SHAPE is what is assertable here).
      const history = page.getByTestId('stats-history')
      // Server order (occurred_at DESC, rowid DESC) is the REVERSE of the
      // batch order: e7 D(skip), e6 A, e5 C, e4 B, e3 A, e2 A, e1 A.
      await expect(history.getByTestId('stats-history-row')).toHaveText([
        /Stats Track D/,
        /Stats Track A/,
        /Stats Track C/,
        /Stats Track B/,
        /Stats Track A/,
        /Stats Track A/,
        /Stats Track A/,
      ])
      await expect(history.getByTestId('stats-history-time').first()).toHaveText(
        /ago|just now/,
      )
      // Null-projection arms: every seeded row carries artist + album (the
      // em dash arm is vitest's; here the data renders).
      await expect(history.getByText('Stats Artist Alpha').first()).toBeVisible()

      // --- Window switch: the request shape carries the CHOSEN days, and
      // the render survives (server-stamped rows sit inside every window —
      // invariant 16; count deltas are U3's pytest territory).
      const windowSelector = page.getByTestId('stats-window-selector')
      await expect(windowSelector).toBeVisible()
      const refetch90 = page.waitForResponse(
        (response) =>
          isSummaryUrl(shape, response.url()) && new URL(response.url()).searchParams.get('days') === '90',
      )
      const historyRefetch90 = page.waitForResponse(
        (response) => isHistoryUrl(shape, response.url()),
      )
      await windowSelector.click()
      await page.getByRole('option', { name: 'Last 90 days' }).click()
      await refetch90
      await historyRefetch90
      await expect(page.getByTestId('stats-summary')).toHaveText(/90 days — 6 plays, 1 skip/)
      await expect(artists.getByText('Stats Artist Alpha')).toBeVisible()
      // Bars re-normalize per render (still 100 at the top).
      await expect(artists.getByRole('progressbar').first()).toHaveAttribute(
        'aria-valuenow',
        '100',
      )

      const refetch7 = page.waitForResponse(
        (response) =>
          isSummaryUrl(shape, response.url()) && new URL(response.url()).searchParams.get('days') === '7',
      )
      await windowSelector.click()
      await page.getByRole('option', { name: 'Last 7 days' }).click()
      await refetch7
      await expect(page.getByTestId('stats-summary')).toHaveText(/7 days — 6 plays, 1 skip/)

      // --- Cross-user isolation: ONE context sending the foreign identity
      // header gets the empty state, while the headerless context above
      // shows content (invariant 7's resolution is the only identity the
      // stats surface reads — invariant 37).
      const foreignContext = await browser.newContext({
        extraHTTPHeaders: {
          ...(shape.extraHTTPHeaders ?? {}),
          'X-Remote-User-Id': 'e2e-foreign-user',
        },
      })
      const foreignPage = await foreignContext.newPage()
      await foreignPage.goto(`${shape.path}#/stats`)
      await expect(foreignPage.getByTestId('stats-empty')).toHaveText(
        /No listening activity in this window/,
      )
      await expect(foreignPage.getByTestId('stats-history')).toHaveCount(0)
      await expect(foreignPage.getByTestId('stats-top-artists')).toHaveCount(0)
      // The headerless page still shows the rows (the two contexts did not
      // interfere — the isolation is per-identity, not per-run).
      await expect(page.getByTestId('stats-history-row').first()).toBeVisible()
      await foreignContext.close()
    })
  })
}
