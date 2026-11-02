import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { PlayerPickerDialog } from './PlayerPickerDialog'
import { getPlayerId, __resetForTests } from '../lib/playbackSession'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'
import { ma502 } from '../test/fixtures'
import type { PlaybackSelector, PlayerInfo } from '../lib/types'

// Unit-04 step 2, criteria 2/4 (vitest half): the player picker — ONE
// GET /api/players per open (reopen → second GET), `bedroom-speaker`
// (available: false) disabled and unpressable, `kitchen-speaker` select
// firing EXACTLY ONE POST /api/playback-plan/play with each selector form,
// the in-flight double-click guard, success Snackbar + close, and the
// criterion-4 rule: play failures (404 player_not_found / 502 ma_error) and
// the list-load 502 surface `detail` while the dialog STAYS OPEN for retry.

const NOW = '2026-10-27T14:13:37.261359Z'

const kitchen: PlayerInfo = {
  player_id: 'kitchen-speaker',
  name: 'Kitchen',
  available: true,
  powered: true,
}
const bedroom: PlayerInfo = {
  player_id: 'bedroom-speaker',
  name: 'Bedroom',
  available: false,
  powered: false,
}

// PlayResponseBody (mirror of app/api/playback.py PlayPlanOut, U2-frozen).
const playBody = {
  selector: 'playlist',
  playlist: null,
  generated_at: NOW,
  items: [],
  queue: { queue_id: 'q-1', state: 'playing', current_index: 0 },
}

interface PickerStubOptions {
  players?: StubResponse
  play?: StubResponse
}

function stubPicker(opts: PickerStubOptions = {}) {
  const players = opts.players ?? { status: 200, body: [kitchen, bedroom] }
  const play = opts.play ?? { status: 200, body: playBody }
  const { calls } = stubFetch((url, callIndex) => {
    const method = calls[callIndex]?.init.method ?? 'GET'
    if (url === '/api/players' && method === 'GET') {
      return players
    }
    if (url === '/api/playback-plan/play' && method === 'POST') {
      return play
    }
    return { status: 404, body: { error: { type: 'not_found', detail: url } } }
  })
  const getTo = (url: string) =>
    calls.filter((call) => call.url === url && (call.init.method ?? 'GET') === 'GET')
  const postTo = (url: string) =>
    calls.filter((call) => call.url === url && call.init.method === 'POST')
  return { calls, getTo, postTo }
}

// The controlled parent the views use (open/close owned by the caller).
function renderPicker(selector: PlaybackSelector | null, onClose = (): void => {}) {
  let setOpen: (open: boolean) => void = () => {}
  function Parent() {
    const [open, setOpenState] = useState(true)
    setOpen = setOpenState
    // The views own open-state: closing means the parent flips open AND the
    // caller's onClose runs (the spy observes, the parent unmounts).
    return (
      <PlayerPickerDialog
        open={open}
        onClose={() => {
          setOpenState(false)
          onClose()
        }}
        selector={selector}
      />
    )
  }
  render(
    <ThemeProvider theme={createTheme()}>
      <Parent />
    </ThemeProvider>,
  )
  return { setOpen: (next: boolean): void => act(() => setOpen(next)) }
}

async function playersVisible(): Promise<void> {
  await screen.findByText('Kitchen')
}

const rowButton = (name: string | RegExp): HTMLElement =>
  within(screen.getByRole('dialog')).getByRole('button', { name })

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('PlayerPickerDialog — list lifecycle', () => {
  it('fetches GET /api/players once per open; closing and reopening fetches again', async () => {
    const { getTo } = stubPicker()
    const { setOpen } = renderPicker({ playlist_id: 5 })
    await playersVisible()
    expect(getTo('/api/players')).toHaveLength(1)
    // Stays open through re-renders without refetching.
    setOpen(true)
    expect(getTo('/api/players')).toHaveLength(1)
    setOpen(false)
    setOpen(true)
    await playersVisible()
    expect(getTo('/api/players')).toHaveLength(2)
  })

  it('shows a loading line before the response lands', () => {
    stubPicker({ players: { status: 200, body: [] } })
    renderPicker({ playlist_id: 5 })
    expect(screen.getByText('Loading players…')).toBeInTheDocument()
  })

  it('an empty player list renders a clear empty state', async () => {
    stubPicker({ players: { status: 200, body: [] } })
    renderPicker({ playlist_id: 5 })
    expect(await screen.findByText('No players found')).toBeInTheDocument()
  })

  it('a list-load 502 (ma_error) surfaces the detail and keeps the dialog open', async () => {
    const { postTo } = stubPicker({ players: { status: 502, body: ma502 } })
    renderPicker({ playlist_id: 5 })
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardError')
    expect(alert).toHaveTextContent(ma502.error.detail)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(postTo('/api/playback-plan/play')).toHaveLength(0)
  })

  it('open with a null selector renders nothing and fires no request (never playOn(null))', () => {
    const { calls } = stubPicker()
    renderPicker(null)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.queryByText('Loading players…')).toBeNull()
    expect(calls).toHaveLength(0)
  })

  it('Cancel closes via onClose', async () => {
    stubPicker()
    const onClose = vi.fn()
    renderPicker({ playlist_id: 5 }, onClose)
    await playersVisible()
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('PlayerPickerDialog — unavailable player (criterion 2)', () => {
  it('bedroom-speaker (available: false) renders disabled with an "unavailable" caption and cannot be pressed (no POST)', async () => {
    const { postTo } = stubPicker()
    renderPicker({ playlist_id: 5 })
    await playersVisible()
    const disabledRow = rowButton(/Bedroom/)
    // The disabled attribute of MUI's div-based ButtonBase is
    // aria-disabled="true" (+ Mui-disabled, which sets pointer-events:none
    // and guards its own click handler) — no native `disabled` exists on a
    // div, so this is what "disabled" renders as for a ListItemButton.
    expect(disabledRow).toHaveAttribute('aria-disabled', 'true')
    expect(disabledRow).toHaveClass('Mui-disabled')
    expect(disabledRow).toHaveTextContent('unavailable')
    // Unpressable: fireEvent bypasses userEvent's disabled guard, and on
    // the installed @mui/material 7.3.11 ButtonBase passes onClick through
    // UNGUARDED (its !disabled checks are keyboard-path only) while
    // synthetic dispatch bypasses Mui-disabled's pointer-events CSS — the
    // activation DOES reach select(); what blocks the POST is select()'s
    // own !player.available guard (PlayerPickerDialog.tsx, the component
    // comment at the guard is the accurate account).
    fireEvent.click(disabledRow)
    await waitFor(() => expect(postTo('/api/playback-plan/play')).toHaveLength(0))
    expect(postTo('/api/playback-plan/play')).toHaveLength(0)
  })
})

describe('PlayerPickerDialog — select fires exactly one play (criterion 2)', () => {
  const selectorForms: Array<[string, PlaybackSelector]> = [
    ['playlist_id', { playlist_id: 5 }],
    ['track_id', { track_id: 11 }],
    ['provider+item_id', { provider: 'local--1', item_id: 'f-1' }],
  ]

  it.each(selectorForms)(
    'the %s selector: kitchen select → EXACTLY ONE POST {player_id, …selector} verbatim',
    async (_label, selector) => {
      const { postTo } = stubPicker()
      renderPicker(selector)
      await playersVisible()
      await userEvent.click(rowButton(/Kitchen/))
      await waitFor(() => expect(postTo('/api/playback-plan/play')).toHaveLength(1))
      expect(
        JSON.parse(String(postTo('/api/playback-plan/play')[0]?.init.body)) as Record<
          string,
          unknown
        >,
      ).toEqual({ player_id: 'kitchen-speaker', ...selector })
    },
  )

  it('a rapid double-click still fires exactly ONE POST (in-flight disable)', async () => {
    const { postTo } = stubPicker()
    renderPicker({ playlist_id: 5 })
    await playersVisible()
    const kitchenRow = rowButton(/Kitchen/)
    // Two synchronous activations: the ref/playingId guard must collapse
    // them into one request (the frozen single-play contract).
    fireEvent.click(kitchenRow)
    fireEvent.click(kitchenRow)
    await waitFor(() => expect(postTo('/api/playback-plan/play')).toHaveLength(1))
    await Promise.resolve()
    expect(postTo('/api/playback-plan/play')).toHaveLength(1)
  })

  it('success closes the dialog and shows the success Snackbar', async () => {
    stubPicker()
    const onClose = vi.fn()
    renderPicker({ playlist_id: 5 }, onClose)
    await playersVisible()
    await userEvent.click(rowButton(/Kitchen/))
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    // The parent's open=false unmounts the Dialog only after MUI's exit
    // transition settles.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveClass('MuiAlert-standardSuccess')
    expect(alert).toHaveTextContent('Playing on “Kitchen”')
  })
})

describe('PlayerPickerDialog — play failure keeps the dialog open (criterion 4)', () => {
  it('a 404 player_not_found surfaces the detail in an error Snackbar and the dialog stays open for retry', async () => {
    const { postTo } = stubPicker({
      play: {
        status: 404,
        body: { error: { type: 'player_not_found', detail: 'player ghost not found' } },
      },
    })
    renderPicker({ playlist_id: 5 })
    await playersVisible()
    await userEvent.click(rowButton(/Kitchen/))
    // The open Modal aria-hides the rest of the document → observe the
    // Snackbar by text + class (the TrackContextMenu convention).
    const message = await screen.findByText('player ghost not found')
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(postTo('/api/playback-plan/play')).toHaveLength(1)
    // Retry is possible: the row is pressable again.
    expect(rowButton(/Kitchen/)).not.toHaveAttribute('aria-disabled', 'true')
  })

  it('a 502 ma_error surfaces the detail and the dialog stays open', async () => {
    const { postTo } = stubPicker({
      play: {
        status: 502,
        body: {
          error: {
            type: 'ma_error',
            detail: "MA command 'play' failed with HTTP 500: internal error",
          },
        },
      },
    })
    renderPicker({ playlist_id: 5 })
    await playersVisible()
    await userEvent.click(rowButton(/Kitchen/))
    const message = await screen.findByText("MA command 'play' failed with HTTP 500: internal error")
    const alertRoot = message.closest('.MuiAlert-root')
    expect(alertRoot).not.toBeNull()
    expect(alertRoot).toHaveClass('MuiAlert-standardError')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(postTo('/api/playback-plan/play')).toHaveLength(1)
  })
})

describe('PlayerPickerDialog — failed play does NOT write playbackSession (negative seam, review F3)', () => {
  // Same discipline as the success-seam test in NowPlayingBar.test.tsx:
  // the module singleton is reset before the case so a leaked write from
  // any earlier case cannot make the absence-claim pass vacuously.
  beforeEach(() => {
    __resetForTests()
  })

  it('a REJECTED playOn (structured 404 player_not_found) leaves getPlayerId() null', async () => {
    // The seam's other half: NowPlayingBar.test.tsx pins that a
    // SUCCESSFUL playOn writes getPlayerId(); this pins that the failure
    // path does NOT — a ghost player must never mount a bar for itself.
    stubPicker({
      play: {
        status: 404,
        body: { error: { type: 'player_not_found', detail: 'player ghost not found' } },
      },
    })
    renderPicker({ playlist_id: 5 })
    await playersVisible()
    await userEvent.click(rowButton(/Kitchen/))
    // The Snackbar proves the rejection settled — the code path past the
    // await (where the success seam writes) has run without writing.
    await screen.findByText('player ghost not found')
    expect(getPlayerId()).toBeNull()
  })
})
