import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

// Unit-05 step 3, criterion 4 (e2e, OBSERVED): the D1(a)/D5(c) now-playing
// journey on the real stack (uvicorn + mock MA, workers: 1). Seeded 3-item
// static playlist whose item URIs are ALL mock-resolvable fixture identities
// (ma_fixtures._TRACKS_BY_URI: local--1/f-1 = "Midnight City"/M83,
// spotify--s/T1 = "Get Lucky"/Daft Punk, local--1/f-2 = "No Metadata"), so
// the queue stamp — and therefore the BAR — carries real fixture TITLES, not
// the (distinctly-named) seeded titles. Journey per Ingress shape (the
// playback-launch.spec SHAPES matrix): drawer → PlaylistView header "Play
// on…" → picker (Kitchen enabled / Bedroom disabled + "unavailable", the
// U4/S2 pins) → Kitchen → success Snackbar → THE BAR (data-testid
// now-playing-bar) shows "Midnight City" AND at least one GET .../queue
// observed on the wire (the bar's mount poll, waitForResponse). Next
// (aria-label 'Next') → bar shows "Get Lucky" AND the MOCK state moved,
// observed through sonduit via the same-context queue GET: current_index 1,
// current_item qi-2/spotify URI (the D1(a)/D7 claim — not just bar text).
// Play/Pause → the bar icon flips (Pause→Play, the svg <title>) AND the
// subsequent queue GET shows mock state "paused" (the mock toggles
// playing→paused). RELOAD PIN — the spec's chosen honest behaviour
// (playbackSession.ts: module singleton, NO persistence): after a full
// document reload the bar is ABSENT even though the mock queue is still
// mid-playback (readback-observed paused, index 1) — then relaunching via
// "Play on…" brings the bar back showing
// track 1 (play_media replace: current_index 0, state playing); the bar's
// return IS the re-derivation through the picker's success seam.
//
// Determinism (no arbitrary timeouts): every bar control click is preceded
// by a SYNC — await ONE poll GET (ticks every POLL_INTERVAL_MS = 5 s, so the
// wait is ≤1 tick) — and the click follows immediately. The command POST
// then starts ~ms after a poll RESOLVED, so no in-flight poll can land
// mid-POST and transiently overwrite the command-response snapshot (the
// benign-ordering case the Step-2 report accepted); the bar only ever
// receives snapshots consistent with the mock. page.request readbacks never
// interleave with a pending page-level matcher (every readback happens
// after its awaits), so the syncs match browser polls only.
//
// Shared harness DB + queue (workers: 1, invariant 28): TRACK identities are
// STABLE (f-1, T1, f-2 — get_or_insert_track dedupes by
// (provider, provider_item_id), catalog contribution bounded regardless of
// re-runs); only the PLAYLIST name carries the per-run STAMP. The kitchen
// queue is suite-wide (last write wins) — every queue assertion happens in
// its own test immediately after its own play. Identity headers are never
// set (invariant 25): the queue readbacks ride the SAME page context.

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
const SPOTIFY = 'spotify--s'
const KITCHEN = 'kitchen-speaker'
// One stamp per spec-file load (the playback-launch.spec pattern): stable
// across the tests of one shape, different on every harness run.
const STAMP = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`

// The picker's success text (PlayerPickerDialog: `Playing on “${name}”`).
const KITCHEN_SUCCESS = 'Playing on “Kitchen Speaker”'
// compose_uri (app/playback/plan.py): {provider}://track/{provider_item_id}.
const uriOf = (provider: string, providerItemId: string): string =>
  `${provider}://track/${providerItemId}`

const pathname = (url: string): string => new URL(url).pathname
const isPlayUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/playback-plan/play`
const isPlayersUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/players`
const isQueueUrl = (shape: Shape, url: string): boolean =>
  pathname(url) === `${shape.path}api/players/${KITCHEN}/queue`
const isCmdUrl = (shape: Shape, action: string, url: string): boolean =>
  pathname(url) === `${shape.path}api/players/${KITCHEN}/cmd/${action}`

const bar = (page: Page) => page.getByTestId('now-playing-bar')
const staticList = (page: Page) => page.getByRole('list', { name: 'static playlists' })
const dialog = (page: Page) => page.getByRole('dialog')
const playOnTrigger = (page: Page) => page.getByRole('main').getByRole('button', { name: 'Play on…' })

async function gotoApp(page: Page, shape: Shape, hash = '#/library'): Promise<void> {
  await page.goto(`${shape.path}${hash}`)
  await expect(page).toHaveTitle('Sonduit')
  // Harness sanity (AGENTS.md two-claim rule): the U2 placeholder shares
  // <title>Sonduit</title> — the SPA must be what is served.
  await expect(page.getByText('Scaffold shell')).toHaveCount(0)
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

// The picker half (the playback-launch.spec helper, extended only by the
// mount-poll matcher registered BEFORE the Kitchen click — the polling-on-
// the-wire claim). Dialog open, GET /api/players already observed → assert
// the enabled/disabled fixture matrix → Kitchen → EXACTLY ONE play POST with
// the frozen body → success Snackbar → dialog closed → the queue poll GET
// observed on the wire (the bar mounts on the play-success session write and
// polls immediately).
async function playOnKitchen(page: Page, shape: Shape, expectedBody: string): Promise<void> {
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
  const polled = page.waitForResponse(
    (response) => isQueueUrl(shape, response.url()) && response.request().method() === 'GET',
  )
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
  await polled
}

// Await ONE poll GET on the wire (see the determinism header): returns when
// the next tick's response lands, so the following click starts on freshly
// settled server truth with no poll in flight.
async function syncWithPoll(page: Page, shape: Shape): Promise<void> {
  const tick = page.waitForResponse(
    (response) => isQueueUrl(shape, response.url()) && response.request().method() === 'GET',
  )
  await tick
}

interface QueueBody {
  state: string
  current_index: number | null
  current_item: {
    queue_item_id: string
    uri: string
    title: string | null
    artist: string | null
  } | null
}

// The mock-state proof (never just the bar text): GET the queue through the
// SAME page context (identity headers are never set client-side —
// invariant 25).
async function readQueue(page: Page, shape: Shape): Promise<QueueBody> {
  const response = await page.request.get(`${shape.path}api/players/${KITCHEN}/queue`)
  expect(response.ok()).toBeTruthy()
  return (await response.json()) as QueueBody
}

// The three control icons, in DOM order (Previous, Play/Pause, Next) — the
// icon flip is the Play/Pause <title> ('Pause' while playing, 'Play' while
// paused; NowPlayingBar titleAccess, pinned the same way in the vitest file).
const ICONS_PLAYING = ['Previous', 'Pause', 'Next']
const ICONS_PAUSED = ['Previous', 'Play', 'Next']

for (const shape of SHAPES) {
  test.describe(`Ingress shape: ${shape.name} — now playing`, () => {
    test.use(shape.extraHTTPHeaders ? { extraHTTPHeaders: shape.extraHTTPHeaders } : {})

    test('launch → bar shows fixture track 1 (queue poll on the wire) → Next → mock state moves (queue GET) → Play/Pause flips mock state → reload → bar ABSENT → relaunch → bar returns on track 1', async ({
      page,
    }) => {
      // Stable fixture identities (see the header): the mock stamps queue
      // items from the RECEIVED URIs, so all three carry fixture titles.
      const name = `NP Journey ${shape.name} ${STAMP}`
      const seed = await page.request.post(`${shape.path}api/playlists`, {
        data: {
          name,
          is_smart: false,
          items: [
            { provider: LOCAL, provider_item_id: 'f-1', title: 'Midnight City' },
            { provider: SPOTIFY, provider_item_id: 'T1', title: 'NP Item Two' },
            { provider: LOCAL, provider_item_id: 'f-2', title: 'NP Item Three' },
          ],
        },
      })
      expect(seed.ok()).toBeTruthy()
      const created = (await seed.json()) as { id: number; track_count: number }
      expect(created.track_count).toBe(3)

      const id = await openFromDrawer(page, shape, name, 3)
      const trigger = playOnTrigger(page)
      await expect(trigger).toBeVisible()

      // The picker fetches GET /api/players ONCE per open (register first).
      const playersLoaded = page.waitForResponse(
        (response) => isPlayersUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await trigger.click()
      await playersLoaded
      await playOnKitchen(page, shape, `{"player_id":"${KITCHEN}","playlist_id":${created.id}}`)
      expect(id).toBe(created.id)

      // THE BAR (observed): fixture track 1's title/artist (mock-stamped —
      // never the seeded titles for items 2/3) + the three whitelisted
      // controls, Pause icon while the mock is playing.
      await expect(bar(page)).toBeVisible()
      await expect(bar(page).getByText('Midnight City')).toBeVisible()
      await expect(bar(page).getByText('M83')).toBeVisible()
      await expect(bar(page).locator('svg title')).toHaveText(ICONS_PLAYING)

      // Next: sync on a poll tick, click, the /cmd/next POST observed, the
      // bar shows item 2 — and the MOCK state moved (current_index 1,
      // current_item qi-2 on the spotify fixture identity), observed through
      // sonduit via the same-context queue GET.
      await syncWithPoll(page, shape)
      const nextPost = page.waitForResponse(
        (response) => isCmdUrl(shape, 'next', response.url()) && response.request().method() === 'POST',
      )
      await bar(page).getByRole('button', { name: 'Next' }).click()
      expect((await nextPost).status()).toBe(200)
      await expect(bar(page).getByText('Get Lucky')).toBeVisible()
      await expect(bar(page).getByText('Daft Punk')).toBeVisible()
      const afterNext = await readQueue(page, shape)
      expect(afterNext.state).toBe('playing')
      expect(afterNext.current_index).toBe(1)
      expect(afterNext.current_item).toMatchObject({
        queue_item_id: 'qi-2',
        uri: uriOf(SPOTIFY, 'T1'),
        title: 'Get Lucky',
        artist: 'Daft Punk',
      })

      // Play/Pause: the icon flips AND the mock `state` flips (the mock
      // toggles playing→paused) — asserted via a subsequent queue GET.
      await syncWithPoll(page, shape)
      const pausePost = page.waitForResponse(
        (response) =>
          isCmdUrl(shape, 'play_pause', response.url()) && response.request().method() === 'POST',
      )
      await bar(page).getByRole('button', { name: 'Play/Pause' }).click()
      expect((await pausePost).status()).toBe(200)
      await expect(bar(page).locator('svg title')).toHaveText(ICONS_PAUSED)
      await expect(bar(page).getByText('Get Lucky')).toBeVisible()
      const afterPause = await readQueue(page, shape)
      expect(afterPause.state).toBe('paused')
      expect(afterPause.current_index).toBe(1)

      // RELOAD PIN (the spec's chosen honest behaviour — playbackSession.ts
      // is a module singleton with NO persistence): a full document reload
      // while the mock is STILL mid-playback on track 2 (paused — the
      // state the Play/Pause click above left it in) → the bar is absent.
      // The same testid was visible moments ago above (two-claim rule: the
      // harness can see a present bar); absence here = the session died
      // with the page, no fake persistence.
      await page.reload()
      await expect(page).toHaveTitle('Sonduit')
      await expect(page.getByText('Scaffold shell')).toHaveCount(0)
      await expect(bar(page)).toHaveCount(0)
      // The reload pin's OTHER half (review F5), observed in the same
      // breath as the absence: the mock is STILL mid-playback (paused
      // track 2 — the post-pause state, current_index 1) at the very
      // moment the bar is gone. Without this, bar-absence could equally
      // mean the queue itself had stopped; the readback pins it means
      // ONLY the session died with the page.
      const afterReload = await readQueue(page, shape)
      expect(afterReload.state).toBe('paused')
      expect(afterReload.current_index).toBe(1)

      // Relaunch via "Play on…": the bar's appearance after relaunch IS the
      // re-derivation (the picker's success seam writes the session again),
      // and play_media's replace semantics reset the mock to track 1.
      await expect(trigger).toBeVisible()
      const playersLoadedAgain = page.waitForResponse(
        (response) => isPlayersUrl(shape, response.url()) && response.request().method() === 'GET',
      )
      await trigger.click()
      await playersLoadedAgain
      await playOnKitchen(page, shape, `{"player_id":"${KITCHEN}","playlist_id":${created.id}}`)
      await expect(bar(page)).toBeVisible()
      await expect(bar(page).getByText('Midnight City')).toBeVisible()
      await expect(bar(page).locator('svg title')).toHaveText(ICONS_PLAYING)
      const afterRelaunch = await readQueue(page, shape)
      expect(afterRelaunch.state).toBe('playing')
      expect(afterRelaunch.current_index).toBe(0)
      expect(afterRelaunch.current_item).toMatchObject({
        uri: uriOf(LOCAL, 'f-1'),
        title: 'Midnight City',
      })
    })
  })
}
