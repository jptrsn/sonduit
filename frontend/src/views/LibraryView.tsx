import { useCallback, useEffect, useRef, useState } from 'react'
import MoreVert from '@mui/icons-material/MoreVert'
import { Alert, Button, IconButton, TextField, Typography } from '@mui/material'
import { Artwork } from '../components/Artwork'
import { RatingStars } from '../components/RatingStars'
import { TrackContextMenu, payloadFromTrackRow } from '../components/TrackContextMenu'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, apiFetch } from '../lib/api'
import { formatDuration } from '../lib/format'
import type { ItemPayload, TrackRow } from '../lib/types'

const PAGE_SIZE = 200
const DEBOUNCE_MS = 300
const EM_DASH = '—'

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

// Central table over GET /api/tracks (unit-05 step 2, criteria 3–4, D4):
// pages of 200 appended via the VirtualTable's onApproachBottom (in-flight
// guard, stop at rows.length >= total), "N of M" header, and a dedicated
// search TextField debounced 300 ms into the server-side `q` param (each q
// change resets the page cursor to offset 0 and REPLACES the rows).
export function LibraryView() {
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [rows, setRows] = useState<TrackRow[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<FetchError | null>(null)
  const [retryTick, setRetryTick] = useState(0)
  // D6 context menu: one menu per view, opened by either trigger (the row
  // contextmenu or the row's "row actions" IconButton — parity, criterion 10).
  const [menu, setMenu] = useState<{ anchor: HTMLElement; identity: ItemPayload } | null>(null)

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

  // Initial load and every q change / Retry: exactly one page-0 fetch whose
  // response REPLACES the rows and resets the offset cursor.
  useEffect(() => {
    let cancelled = false
    const gen = ++generationRef.current
    inFlightRef.current = true
    setRows(null)
    setError(null)
    apiFetch<TrackListOut>(
      `/tracks?limit=${PAGE_SIZE}&offset=0${q === '' ? '' : `&q=${encodeURIComponent(q)}`}`,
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
  }, [q, retryTick])

  const loadMore = useCallback(() => {
    if (rows === null || inFlightRef.current || rows.length >= total) {
      return
    }
    const gen = generationRef.current
    inFlightRef.current = true
    apiFetch<TrackListOut>(
      `/tracks?limit=${PAGE_SIZE}&offset=${rows.length}${q === '' ? '' : `&q=${encodeURIComponent(q)}`}`,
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
  }, [rows, total, q])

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

  return (
    <>
      <TextField
        size="small"
        placeholder="Search library"
        inputProps={{ 'aria-label': 'library search' }}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        sx={{ mb: 1, maxWidth: 320 }}
      />
      {rows === null && error === null && (
        <Typography variant="body2">Loading…</Typography>
      )}
      {error !== null && (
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
      {rows !== null && error === null && (
        <>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {`${rows.length} of ${total}`}
          </Typography>
          <VirtualTable<TrackRow>
            rows={rows}
            columns={columns}
            getRowKey={(row) => row.id}
            onRowContextMenu={(row, _index, event) => {
              openMenu(row, event.currentTarget as HTMLElement)
            }}
            onApproachBottom={loadMore}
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
