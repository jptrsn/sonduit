import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Button, Typography } from '@mui/material'
import { Artwork } from '../components/Artwork'
import { TrackContextMenu, payloadFromSearchRow } from '../components/TrackContextMenu'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, apiFetch } from '../lib/api'
import { formatDuration } from '../lib/format'
import type { ItemPayload, SearchRow } from '../lib/types'

const DEBOUNCE_MS = 300
const MIN_QUERY = 2
const EM_DASH = '—'
const MA_DOWN_TYPES = new Set(['ma_unavailable', 'ma_error'])

// D4 Search adapter over the frozen SearchResult shape: artwork, name,
// media_type, artist/album (em-dash joined, nulls skipped), provider,
// duration (formatDuration already yields the em dash for null).
const columns: VirtualColumn<SearchRow>[] = [
  {
    id: 'artwork',
    header: 'Artwork',
    renderCell: (row) => <Artwork src={row.artwork_url} alt={row.name} />,
  },
  { id: 'name', header: 'Name', renderCell: (row) => row.name },
  { id: 'type', header: 'Type', renderCell: (row) => row.media_type },
  {
    id: 'artist-album',
    header: 'Artist / Album',
    renderCell: (row) =>
      [row.artist, row.album]
        .filter((part): part is string => part !== null && part !== '')
        .join(` ${EM_DASH} `) || EM_DASH,
  },
  { id: 'provider', header: 'Provider', renderCell: (row) => row.provider },
  {
    id: 'duration',
    header: 'Duration',
    align: 'right',
    renderCell: (row) => formatDuration(row.duration),
  },
]

// D3 app-bar search results view. The parent renders this only while the
// app-bar field is non-empty (clearing returns to the previous view); this
// component owns the debounce: <2 chars (after trim) never fetches, >=2
// chars coalesce successive keystrokes inside a 300 ms window to ONE
// GET /api/search?q=… (the server caps the combined result list).
export function SearchView({ query }: { query: string }) {
  const trimmed = query.trim()
  const [rows, setRows] = useState<SearchRow[] | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(true)
  // Only the newest fetch may commit state — a slow earlier response must
  // not overwrite a newer query's results after coalescing.
  const requestIdRef = useRef(0)
  // U4 criterion 1 (criterion-10 parity with BrowseView): one D6 menu per
  // view, opened by row contextmenu on SEARCH-TRACK rows only —
  // payloadFromSearchRow nulls any non-track result (no track identity →
  // no menu, the browse rule).
  const [menu, setMenu] = useState<{ anchor: HTMLElement; identity: ItemPayload } | null>(null)

  const runFetch = useCallback((q: string) => {
    const id = ++requestIdRef.current
    setLoading(true)
    setError(null)
    setMenu(null)
    apiFetch<SearchRow[]>(`/search?q=${encodeURIComponent(q)}`)
      .then((items) => {
        if (requestIdRef.current !== id) {
          return
        }
        setRows(items)
        setLoading(false)
      })
      .catch((err: unknown) => {
        if (requestIdRef.current !== id) {
          return
        }
        setError(
          err instanceof ApiError
            ? err
            : new ApiError('network_error', err instanceof Error ? err.message : String(err)),
        )
        setLoading(false)
      })
  }, [])

  useEffect(() => {
    if (trimmed.length < MIN_QUERY) {
      return
    }
    setLoading(true)
    const timer = setTimeout(() => {
      runFetch(trimmed)
    }, DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
    }
  }, [trimmed, runFetch])

  if (trimmed.length < MIN_QUERY) {
    return <Typography variant="body2">Type at least 2 characters to search</Typography>
  }
  if (error !== null) {
    if (MA_DOWN_TYPES.has(error.type)) {
      return (
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={() => runFetch(trimmed)}>
              Retry
            </Button>
          }
        >
          Music Assistant error ({error.type}): {error.detail}
        </Alert>
      )
    }
    return <Alert severity="error">Search failed: {error.type}</Alert>
  }
  if (loading) {
    return <Typography variant="body2">Searching…</Typography>
  }
  const openMenu = (row: SearchRow, anchor: HTMLElement): void => {
    const identity = payloadFromSearchRow(row)
    if (identity !== null) {
      setMenu({ anchor, identity })
    }
  }

  return (
    <>
      <VirtualTable<SearchRow>
        rows={rows ?? []}
        columns={columns}
        getRowKey={(row) => `${row.provider}:${row.media_type}:${row.item_id}`}
        onRowContextMenu={(row, _index, event) => {
          if (row.media_type === 'track') {
            openMenu(row, event.currentTarget as HTMLElement)
          }
        }}
      />
      <TrackContextMenu
        anchor={menu?.anchor ?? null}
        identity={menu?.identity ?? null}
        onClose={() => setMenu(null)}
      />
    </>
  )
}

export default SearchView
