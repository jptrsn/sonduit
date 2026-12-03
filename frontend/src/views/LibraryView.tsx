import { useCallback, useEffect, useRef, useState } from 'react'
import type { HTMLAttributes } from 'react'
import MoreVert from '@mui/icons-material/MoreVert'
import {
  Alert,
  Box,
  Button,
  IconButton,
  MenuItem,
  Select,
  TextField,
  Typography,
} from '@mui/material'
import type { SelectChangeEvent } from '@mui/material'
import { useSearchParams } from 'react-router-dom'
import { Artwork } from '../components/Artwork'
import { RatingStars } from '../components/RatingStars'
import { TrackContextMenu, payloadFromTrackRow } from '../components/TrackContextMenu'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, apiFetch, getSurprise } from '../lib/api'
import { formatDuration } from '../lib/format'
import type { ItemPayload, SurpriseRow, TrackRow } from '../lib/types'

const PAGE_SIZE = 200
const DEBOUNCE_MS = 300
const EM_DASH = '—'

// D5's toolbar draw: the frozen contract's `?limit=10`. Ten is a page a person
// can scan, and the backend clamps the parameter into 1–50 anyway.
const SURPRISE_LIMIT = 10

// The toolbar's sort arms — the wire values of backend/app/api/tracks.py's
// `sort` Literal. The labels are the product's words; only the VALUE ever
// reaches the query string, so the labels can be reworded without drifting.
const SORT_OPTIONS = [
  { value: 'date_added', label: 'Recently added' },
  { value: 'affinity', label: 'Affinity' },
] as const

type TrackSort = (typeof SORT_OPTIONS)[number]['value']

// Mirror of app/api/tracks.py TrackListOut (GET /api/tracks).
interface TrackListOut {
  items: TrackRow[]
  total: number
}

interface FetchError {
  type: string
  detail: string
}

// D4: date_added is rendered via Intl.DateTimeFormat; NULL last_* columns
// render as the em dash.
const dateFormatter = new Intl.DateTimeFormat()

function formatDate(iso: string | null): string {
  if (iso === null) {
    return EM_DASH
  }
  return dateFormatter.format(new Date(iso))
}

// D4 Library adapter name cell: title — artist — album, skipping null parts.
function nameLabel(row: TrackRow): string {
  return [row.title, row.artist, row.album]
    .filter((part): part is string => part !== null && part !== '')
    .join(` ${EM_DASH} `)
}

function toFetchError(err: unknown): FetchError {
  if (err instanceof ApiError) {
    return { type: err.type, detail: err.detail }
  }
  return { type: 'error', detail: err instanceof Error ? err.message : String(err) }
}

// The library fetch's `sort` suffix. Only the NON-default arm adds a parameter:
// omitting `sort` is the endpoint's documented default, so the URL the view sends
// for "Recently added" is byte-for-byte what it sent before U6 (the frozen
// contract's "default date_added behavior byte-identical", extended to the client).
function sortSuffix(sort: TrackSort): string {
  return sort === 'date_added' ? '' : `&sort=${sort}`
}

// The documented `?seed=` passthrough (frozen contract): the Surprise-me button
// forwards a seed found in the URL, so an e2e run gets a deterministic draw with
// no UI copy and no dev-only affordance. Both query positions are read — the
// hash route's own (`#/library?seed=42`, what a navigation produces) and the
// document's (`/?seed=42#/library`, what a harness that only controls the
// document URL can set) — because a hash-routed app has two, and a test author
// should not have to know which one the router owns.
//
// A value that is not a plain integer is IGNORED, leaving the draw to the
// server's own entropy: a stale bookmark like `?seed=abc` must not 422 the toolbar.
export function readSurpriseSeed(routeSearch: string, documentSearch: string): number | undefined {
  for (const search of [routeSearch, documentSearch]) {
    const raw = new URLSearchParams(search).get('seed')?.trim() ?? ''
    if (/^-?\d+$/.test(raw)) {
      return Number(raw)
    }
  }
  return undefined
}

// Central table over GET /api/tracks (unit-05 step 2, criteria 3–4, D4):
// pages of 200 appended via the VirtualTable's onApproachBottom (in-flight
// guard, stop at rows.length >= total), "N of M" header, and a dedicated
// search TextField debounced 300 ms into the server-side `q` param (each q
// change resets the page cursor to offset 0 and REPLACES the rows).
//
// U6 (intent 9 D6) adds the TOOLBAR the view never had, and nothing else: the
// sort control rides the same paged fetch as one extra `&sort=` parameter (the
// default arm is byte-identical server-side), and the Surprise-me draw is
// EPHEMERAL — it swaps the rows for the drawn set and Clear restores the library.
// A drawn row is a `SurpriseItemOut`, which IS a `TrackOut` plus `score`
// (U4's shape pin), so it renders through the SAME columns and the SAME
// TrackContextMenu: no row component changed and the menu got no new props.
export function LibraryView() {
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<TrackSort>('date_added')
  const [rows, setRows] = useState<TrackRow[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<FetchError | null>(null)
  const [retryTick, setRetryTick] = useState(0)
  // The draw lives in its OWN state, never in `rows`/`total`/`error`: Clear is a
  // mode flip rather than a re-derivation, and a failed draw can never overwrite
  // what the library had loaded.
  const [drawn, setDrawn] = useState(false)
  const [surpriseRows, setSurpriseRows] = useState<SurpriseRow[] | null>(null)
  const [surpriseError, setSurpriseError] = useState<FetchError | null>(null)
  const [surpriseTick, setSurpriseTick] = useState(0)
  // D6 context menu: one menu per view, opened by either trigger (the row
  // contextmenu or the row's "row actions" IconButton — parity, criterion 10).
  const [menu, setMenu] = useState<{ anchor: HTMLElement; identity: ItemPayload } | null>(null)
  const [searchParams] = useSearchParams()

  // inFlight is a ref, not state: onApproachBottom fires from the
  // VirtualTable's effect, so the guard must be visible synchronously to
  // back-to-back calls within one flush. generationRef invalidates late
  // responses after a q change / Retry replaced the page-0 fetch.
  const inFlightRef = useRef(false)
  const generationRef = useRef(0)

  // D4: 300 ms debounce — keystrokes coalesce into one server-side q change.
  useEffect(() => {
    const timer = setTimeout(() => setQ(query), DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [query])

  // Initial load and every q / sort / Retry change: exactly one page-0 fetch whose
  // response REPLACES the rows and resets the offset cursor. Skipped while the
  // draw is showing — the library is off screen, so refetching it would be a read
  // nobody asked for; Clear re-enters this effect through `drawn`.
  useEffect(() => {
    if (drawn) {
      return
    }
    let cancelled = false
    const gen = ++generationRef.current
    inFlightRef.current = true
    setRows(null)
    setError(null)
    apiFetch<TrackListOut>(
      `/tracks?limit=${PAGE_SIZE}&offset=0${sortSuffix(sort)}${q === '' ? '' : `&q=${encodeURIComponent(q)}`}`,
    )
      .then((data) => {
        if (cancelled || gen !== generationRef.current) {
          return
        }
        setRows(data.items)
        setTotal(data.total)
        inFlightRef.current = false
      })
      .catch((err: unknown) => {
        if (cancelled || gen !== generationRef.current) {
          return
        }
        setError(toFetchError(err))
        inFlightRef.current = false
      })
    return () => {
      cancelled = true
    }
  }, [q, sort, retryTick, drawn])

  // The draw (D5): one GET /api/library/surprise per click. The seed comes from
  // the documented URL passthrough; with none the server draws from its own
  // entropy. Re-runs only on the draw's own Retry — a surprise is a one-shot
  // answer, and the route writes nothing, so re-asking the same URL with the same
  // seed is the documented determinism rather than a refresh.
  useEffect(() => {
    if (!drawn) {
      return
    }
    let cancelled = false
    setSurpriseRows(null)
    setSurpriseError(null)
    getSurprise(SURPRISE_LIMIT, readSurpriseSeed(searchParams.toString(), window.location.search))
      .then((data) => {
        if (!cancelled) {
          setSurpriseRows(data.items)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setSurpriseError(toFetchError(err))
        }
      })
    return () => {
      cancelled = true
    }
    // `searchParams` is read at draw time only. A hash-query change while a draw
    // is on screen must not silently re-draw the table out from under a context
    // menu anchored to one of its rows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawn, surpriseTick])

  const loadMore = useCallback(() => {
    if (drawn || rows === null || inFlightRef.current || rows.length >= total) {
      return
    }
    const gen = generationRef.current
    inFlightRef.current = true
    apiFetch<TrackListOut>(
      `/tracks?limit=${PAGE_SIZE}&offset=${rows.length}${sortSuffix(sort)}${q === '' ? '' : `&q=${encodeURIComponent(q)}`}`,
    )
      .then((data) => {
        if (gen !== generationRef.current) {
          return
        }
        setRows((prev) => {
          // The offset cursor over a date_added DESC list can re-serve
          // boundary rows when a lazy insertion shifts the window mid
          // paging (instant-create indexes rows) — dedupe by id on append.
          const seen = new Set((prev ?? []).map((row) => row.id))
          return [...(prev ?? []), ...data.items.filter((row) => !seen.has(row.id))]
        })
        setTotal(data.total)
      })
      .catch((err: unknown) => {
        if (gen === generationRef.current) {
          setError(toFetchError(err))
        }
      })
      .finally(() => {
        if (gen === generationRef.current) {
          inFlightRef.current = false
        }
      })
  }, [rows, total, q, sort, drawn])

  const openMenu = (row: TrackRow, anchor: HTMLElement): void => {
    setMenu({ anchor, identity: payloadFromTrackRow(row) })
  }

  const columns: VirtualColumn<TrackRow>[] = [
    {
      id: 'artwork',
      header: '',
      renderCell: (row) => <Artwork src={row.artwork_url} alt={row.title} />,
    },
    {
      id: 'title',
      header: 'Title',
      renderCell: (row) => nameLabel(row),
    },
    {
      id: 'duration',
      header: 'Duration',
      align: 'right',
      renderCell: (row) => formatDuration(row.duration),
    },
    {
      id: 'plays',
      header: 'Plays',
      align: 'right',
      renderCell: (row) => row.play_count,
    },
    {
      id: 'skips',
      header: 'Skips',
      align: 'right',
      renderCell: (row) => row.skip_count,
    },
    {
      id: 'rating',
      header: 'Rating',
      renderCell: (row) => <RatingStars trackId={row.id} rating={row.rating} interactive />,
    },
    {
      id: 'added',
      header: 'Added',
      renderCell: (row) => formatDate(row.date_added),
    },
    {
      id: 'last-played',
      header: 'Last played',
      renderCell: (row) => formatDate(row.last_played),
    },
    {
      id: 'actions',
      header: '',
      // Every Library row is a track, so every row carries the slot — the
      // same D6 menu the row contextmenu opens (criterion 10 parity).
      renderCell: (row) => (
        <IconButton
          aria-label="row actions"
          size="small"
          onClick={(event) => {
            event.stopPropagation()
            openMenu(row, event.currentTarget)
          }}
        >
          <MoreVert />
        </IconButton>
      ),
    },
  ]

  // One table, two row sources. The columns are the SAME array in both modes —
  // the draw's rows are TrackOut rows, so there is nothing mode-specific to
  // render (and `score` is deliberately not a column: it is the sampler's
  // bookkeeping, not a Library fact).
  const visibleRows: TrackRow[] | null = drawn ? surpriseRows : rows

  return (
    <>
      {/* U6's toolbar (the view had none): the existing search field plus the
          sort control and the Surprise-me pair. `surprise-clear-button` appears
          only while a draw is on screen — the way back is not a hidden control. */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1, flexWrap: 'wrap' }}>
        <TextField
          size="small"
          placeholder="Search library"
          inputProps={{ 'aria-label': 'library search' }}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          sx={{ maxWidth: 320 }}
        />
        <Select
          size="small"
          value={sort}
          onChange={(event: SelectChangeEvent<string>) => setSort(event.target.value as TrackSort)}
          SelectDisplayProps={
            {
              'aria-label': 'library sort',
              'data-testid': 'library-sort-control',
            } as HTMLAttributes<HTMLDivElement>
          }
        >
          {SORT_OPTIONS.map((option) => (
            <MenuItem key={option.value} value={option.value}>
              {option.label}
            </MenuItem>
          ))}
        </Select>
        <Box sx={{ flexGrow: 1 }} />
        <Button
          variant="outlined"
          size="small"
          data-testid="surprise-me-button"
          disabled={drawn && surpriseRows === null && surpriseError === null}
          onClick={() => {
            // While already drawn, clicking again re-draws (a fresh entropy draw
            // when no seed is pinned) — that is what asking to be surprised twice
            // means. From the library it enters draw mode, which fetches once.
            if (drawn) {
              setSurpriseTick((tick) => tick + 1)
            } else {
              setDrawn(true)
            }
          }}
        >
          Surprise me
        </Button>
        {drawn && (
          <Button
            variant="text"
            size="small"
            data-testid="surprise-clear-button"
            onClick={() => {
              setSurpriseRows(null)
              setSurpriseError(null)
              setDrawn(false)
            }}
          >
            Clear
          </Button>
        )}
      </Box>
      {drawn && surpriseRows === null && surpriseError === null && (
        <Typography variant="body2">Drawing a surprise…</Typography>
      )}
      {drawn && surpriseError !== null && (
        <Alert
          severity="error"
          action={
            <Button
              color="inherit"
              size="small"
              data-testid="surprise-retry-button"
              onClick={() => setSurpriseTick((tick) => tick + 1)}
            >
              Retry
            </Button>
          }
        >
          Could not draw a surprise ({surpriseError.type}): {surpriseError.detail}
        </Alert>
      )}
      {!drawn && rows === null && error === null && (
        <Typography variant="body2">Loading…</Typography>
      )}
      {!drawn && error !== null && (
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={() => setRetryTick((tick) => tick + 1)}>
              Retry
            </Button>
          }
        >
          Could not load the library ({error.type}): {error.detail}
        </Alert>
      )}
      {visibleRows !== null && (drawn || error === null) && (
        <>
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ mb: 1 }}
            data-testid={drawn ? 'surprise-count' : undefined}
          >
            {drawn
              ? `${visibleRows.length} surprise${visibleRows.length === 1 ? '' : 's'} — Clear returns the library`
              : `${visibleRows.length} of ${total}`}
          </Typography>
          <VirtualTable<TrackRow>
            rows={visibleRows}
            columns={columns}
            getRowKey={(row) => row.id}
            onRowContextMenu={(row, _index, event) => {
              openMenu(row, event.currentTarget as HTMLElement)
            }}
            // No onApproachBottom while drawn: a draw is a fixed set of rows and
            // the invariant-27 hook is the library's paging contract only.
            onApproachBottom={drawn ? undefined : loadMore}
          />
        </>
      )}
      <TrackContextMenu
        anchor={menu?.anchor ?? null}
        identity={menu?.identity ?? null}
        onClose={() => setMenu(null)}
      />
    </>
  )
}

export default LibraryView
