import { useEffect, useState } from 'react'
import type { HTMLAttributes } from 'react'
import {
  Alert,
  Box,
  Button,
  Divider,
  LinearProgress,
  List,
  ListItem,
  ListItemText,
  MenuItem,
  Select,
  Typography,
} from '@mui/material'
import type { SelectChangeEvent } from '@mui/material'
import { ApiError, getStatsHistory, getStatsSummary } from '../lib/api'
import { formatRelative } from '../lib/format'
import type { StatsHistoryRow, StatsSummary } from '../lib/types'

const EM_DASH = '—'

// D6's window selector values — the summary `days` param. The backend
// CLAMPS days into 1–365 (app/api/stats.py), so every value here is inside
// the accepted range and the picker never needs a clamp of its own.
export const STATS_WINDOWS = [7, 30, 90, 365] as const
const DEFAULT_DAYS = 30

// The history list's LIMIT. Bounded and small (the backend clamps 1–200),
// so this is a plain MUI List — VirtualTable would be the wrong tool
// (invariants 27/28: virtualization is for the whole-table surfaces).
const HISTORY_LIMIT = 50

interface FetchError {
  type: string
  detail: string
}

function toFetchError(err: unknown): FetchError {
  if (err instanceof ApiError) {
    return { type: err.type, detail: err.detail }
  }
  return { type: 'error', detail: err instanceof Error ? err.message : String(err) }
}

// The `Artist — Album` secondary for a row whose projection may carry
// neither (a data gap rendered, not hidden — the em dash standing alone).
// One helper, so the top-track rows and the history rows render the same
// gap the same way (review round 1).
function secondaryLabel(artist: string | null, album: string | null): string {
  const parts = [artist, album].filter((part): part is string => part !== null && part !== '')
  return parts.length > 0 ? parts.join(` ${EM_DASH} `) : EM_DASH
}

interface TopListProps {
  testId: string
  label: string
  rows: { key: string; primary: string; secondary: string | null; plays: number }[]
}

// One top-list: name + count + a LinearProgress whose width is normalized to
// THIS list's maximum, so the longest bar is exactly 100% (frozen contract).
// Per-list normalization (not a global max) is what keeps a light listener's
// top album readable beside their top artist.
function TopList({ testId, label, rows }: TopListProps) {
  const max = Math.max(1, ...rows.map((row) => row.plays))
  return (
    <List dense component="section" aria-label={label} data-testid={testId} sx={{ py: 0 }}>
      {rows.map((row) => (
        <ListItem
          key={row.key}
          data-testid={`${testId}-row`}
          sx={{ display: 'block', px: 0, py: 0.5 }}
        >
          <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
            <ListItemText
              primary={row.primary}
              secondary={row.secondary ?? undefined}
              slotProps={{
                primary: { variant: 'body2', noWrap: true, sx: { minWidth: 0, flexGrow: 1 } },
                secondary: { variant: 'caption' },
              }}
            />
            <Typography
              variant="body2"
              color="text.secondary"
              data-testid={`${testId}-count`}
              sx={{ flexShrink: 0 }}
            >
              {row.plays}
            </Typography>
          </Box>
          <LinearProgress
            variant="determinate"
            value={(row.plays / max) * 100}
            sx={{ mt: 0.5 }}
          />
        </ListItem>
      ))}
    </List>
  )
}

// Intent 9 D6's "Listening stats" view (#/stats): the summary window's three
// top-lists plus recent history, over GET /api/stats/summary and
// GET /api/stats/history (U3).
//
// State discipline (frozen contract): the window is LOCAL useState, the view
// refetches on open and on window change, and nothing here publishes or
// listens to a CustomEvent — invariant 28's two `sonduit:*` events stay the
// only cross-component refresh, and a stats panel reading lazily on open
// needs no third channel. No fetch library either (D9/28's rule): both calls
// are plain apiFetch, which is also what keeps the invariant-25 pin (the SPA
// never sets an identity header) covering them.
//
// History carries no artwork cell: the shipped HistoryItemOut projection has
// no artwork_url, and the cell was dropped rather than amended in (human
// decision 2026-12-02 on #49) — so this file does not import Artwork and no
// backend file changes.
export function StatsView() {
  const [days, setDays] = useState<number>(DEFAULT_DAYS)
  const [summary, setSummary] = useState<StatsSummary | null>(null)
  const [history, setHistory] = useState<StatsHistoryRow[] | null>(null)
  const [error, setError] = useState<FetchError | null>(null)
  const [retryTick, setRetryTick] = useState(0)

  useEffect(() => {
    let cancelled = false
    // Clear on every (re)load so a window switch never renders the previous
    // window's rows under the new window's label while the fetch is in flight.
    setSummary(null)
    setHistory(null)
    setError(null)
    Promise.all([getStatsSummary(days), getStatsHistory(HISTORY_LIMIT)])
      .then(([nextSummary, nextHistory]) => {
        if (cancelled) {
          return
        }
        setSummary(nextSummary)
        setHistory(nextHistory)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(toFetchError(err))
        }
      })
    return () => {
      cancelled = true
    }
  }, [days, retryTick])

  const chooseWindow = (event: SelectChangeEvent<string>): void => {
    setDays(Number(event.target.value))
  }

  const loaded = summary !== null && history !== null

  const artistRows = (summary?.top_artists ?? []).map((row) => ({
    key: row.name,
    primary: row.name,
    secondary: null,
    plays: row.plays,
  }))
  const albumRows = (summary?.top_albums ?? []).map((row) => ({
    key: `${row.album} ${row.artist ?? ''}`,
    primary: row.album,
    // null keeps its meaning here: the AlbumRow contract's null secondary
    // renders no caption line at all (no data exists to gap-render).
    secondary: row.artist,
    plays: row.plays,
  }))
  const trackRows = (summary?.top_tracks ?? []).map((row) => ({
    key: String(row.track_id),
    primary: row.title,
    secondary: secondaryLabel(row.artist, row.album),
    plays: row.plays,
  }))

  const nothingToList =
    loaded &&
    artistRows.length === 0 &&
    albumRows.length === 0 &&
    trackRows.length === 0 &&
    history.length === 0

  return (
    <>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Typography variant="subtitle1" component="h2">
          Listening stats
        </Typography>
        <Box sx={{ flexGrow: 1 }} />
        {/* The testid sits on the combobox element itself (the frozen
            contract's `stats-window-selector`); MUI types SelectDisplayProps
            as HTMLAttributes<HTMLDivElement>, which has no index signature
            for data-*, so the object carries one assertion — the props reach
            the DOM node verbatim. */}
        <Select
          size="small"
          value={String(days)}
          onChange={chooseWindow}
          SelectDisplayProps={
            {
              'aria-label': 'stats window',
              'data-testid': 'stats-window-selector',
            } as HTMLAttributes<HTMLDivElement>
          }
        >
          {STATS_WINDOWS.map((windowDays) => (
            <MenuItem key={windowDays} value={String(windowDays)}>
              Last {windowDays} days
            </MenuItem>
          ))}
        </Select>
      </Box>

      {summary === null && error === null && <Typography variant="body2">Loading…</Typography>}
      {error !== null && (
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={() => setRetryTick((tick) => tick + 1)}>
              Retry
            </Button>
          }
        >
          Could not load your stats ({error.type}): {error.detail}
        </Alert>
      )}
      {summary !== null && error === null && (
        <Typography variant="body2" color="text.secondary" data-testid="stats-summary">
          {`${summary.window_days} days — ${summary.plays} play${
            summary.plays === 1 ? '' : 's'
          }, ${summary.skips} skip${summary.skips === 1 ? '' : 's'}`}
        </Typography>
      )}

      {loaded && nothingToList && (
        <Typography variant="body1" data-testid="stats-empty">
          No listening activity in this window. Plays and skips show up here as you listen.
        </Typography>
      )}

      {loaded && !nothingToList && (
        <>
          {artistRows.length > 0 && (
            <>
              <Typography variant="subtitle2" component="h3" sx={{ mt: 1 }}>
                Top artists
              </Typography>
              <TopList testId="stats-top-artists" label="Top artists" rows={artistRows} />
            </>
          )}
          {albumRows.length > 0 && (
            <>
              <Typography variant="subtitle2" component="h3" sx={{ mt: 1 }}>
                Top albums
              </Typography>
              <TopList testId="stats-top-albums" label="Top albums" rows={albumRows} />
            </>
          )}
          {trackRows.length > 0 && (
            <>
              <Typography variant="subtitle2" component="h3" sx={{ mt: 1 }}>
                Top tracks
              </Typography>
              <TopList testId="stats-top-tracks" label="Top tracks" rows={trackRows} />
            </>
          )}
          <Divider sx={{ my: 2 }} />
          {history !== null && history.length > 0 && (
            <>
              <Typography variant="subtitle2" component="h3">
                Recent history
              </Typography>
              {/* Server order (occurred_at DESC, rowid DESC — app/db/history.py
                  _RECENT) rendered verbatim: the view re-sorts nothing, so
                  what is on screen is what U3 ordered. */}
              <List
                dense
                component="section"
                aria-label="Recent history"
                data-testid="stats-history"
                sx={{ py: 0 }}
              >
                {history.map((row, index) => (
                  <ListItem
                    // Same-second rows are ordered by rowid server-side, so the
                    // index is the only key that cannot collide.
                    key={`${row.track_id}-${row.occurred_at}-${index}`}
                    data-testid="stats-history-row"
                    sx={{ px: 0, py: 0.5, alignItems: 'baseline' }}
                  >
                    <ListItemText
                      primary={row.title}
                      secondary={secondaryLabel(row.artist, row.album)}
                      slotProps={{
                        primary: { variant: 'body2', noWrap: true },
                        secondary: { variant: 'caption' },
                      }}
                    />
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      data-testid="stats-history-time"
                      sx={{ flexShrink: 0, ml: 1 }}
                    >
                      {formatRelative(row.occurred_at)}
                    </Typography>
                  </ListItem>
                ))}
              </List>
            </>
          )}
        </>
      )}
    </>
  )
}

export default StatsView
