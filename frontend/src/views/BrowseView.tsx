import { useEffect, useState } from 'react'
import MoreVert from '@mui/icons-material/MoreVert'
import { Alert, Button, IconButton, Typography } from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Artwork } from '../components/Artwork'
import { TrackContextMenu, payloadFromBrowseRow } from '../components/TrackContextMenu'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, apiFetch } from '../lib/api'
import { parentBrowsePath } from '../lib/browse'
import { formatDuration } from '../lib/format'
import type { BrowseRow, ItemPayload } from '../lib/types'

const EM_DASH = '—'

interface BrowseError {
  type: string
  detail: string
  retryable: boolean
}

// D4 browse adapter name cell: track rows show title — artist — album,
// skipping null parts; every other row shows its `name`.
function nameLabel(row: BrowseRow): string {
  return [row.title ?? row.name, row.artist, row.album]
    .filter((part): part is string => part !== null && part !== '')
    .join(` ${EM_DASH} `)
}

// Central table for one MA browse level (unit-04 step 3, criteria 9–10).
export function BrowseView() {
  const { providerId } = useParams()
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const path = searchParams.get('path') ?? ''

  const [rows, setRows] = useState<BrowseRow[] | null>(null)
  const [error, setError] = useState<BrowseError | null>(null)
  const [loading, setLoading] = useState(true)
  const [retryTick, setRetryTick] = useState(0)
  // D6 context menu (track rows only): one menu per view, opened by either
  // trigger — the row contextmenu or the row's "row actions" IconButton
  // (criterion 10 parity).
  const [menu, setMenu] = useState<{ anchor: HTMLElement; identity: ItemPayload } | null>(null)

  useEffect(() => {
    if (providerId === undefined) {
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    setRows(null)
    setMenu(null)
    // Top level = no `path` query at all (the frozen browse endpoint's shape).
    const query = path === '' ? '' : `?path=${encodeURIComponent(path)}`
    apiFetch<BrowseRow[]>(`/providers/${providerId}/browse${query}`)
      .then((items) => {
        if (!cancelled) setRows(items)
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof ApiError) {
          setError({
            type: err.type,
            detail: err.detail,
            retryable: err.type === 'ma_unavailable' || err.type === 'ma_error',
          })
        } else {
          setError({
            type: 'error',
            detail: err instanceof Error ? err.message : String(err),
            retryable: false,
          })
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [providerId, path, retryTick])

  if (providerId === undefined) {
    return null
  }

  const navigateTo = (target: string): void => {
    navigate(`/providers/${providerId}?path=${encodeURIComponent(target)}`)
  }

  const handleRowClick = (row: BrowseRow): void => {
    if (!row.is_folder) {
      return
    }
    if (row.name === '..') {
      // Up = parentBrowsePath of the current path (invariant 27: computed,
      // never read from the row — the fixture's top-level `..` carries the
      // fake path "root"). The helper returns null at the provider top, so
      // `..` there is a no-op, and it never leaves a trailing separator.
      const parent = parentBrowsePath(providerId, path)
      if (parent !== null) {
        navigateTo(parent)
      }
      return
    }
    if (row.path !== null) {
      navigateTo(row.path)
    }
  }

  // Track rows with a candidate identity open the D6 menu; everything else
  // (folders, candidate-less rows → payloadFromBrowseRow null) opens nothing.
  const openMenu = (row: BrowseRow, anchor: HTMLElement): void => {
    const identity = payloadFromBrowseRow(row)
    if (identity !== null) {
      setMenu({ anchor, identity })
    }
  }

  const columns: VirtualColumn<BrowseRow>[] = [
    {
      id: 'artwork',
      header: '',
      renderCell: (row) => <Artwork src={row.artwork_url} alt={row.name} />,
    },
    {
      id: 'name',
      header: 'Name',
      renderCell: (row) => (row.media_type === 'track' ? nameLabel(row) : row.name),
    },
    {
      id: 'type',
      header: 'Type',
      renderCell: (row) => row.media_type ?? EM_DASH,
    },
    {
      id: 'duration',
      header: 'Duration',
      align: 'right',
      renderCell: (row) => (row.media_type === 'track' ? formatDuration(row.duration) : EM_DASH),
    },
    {
      id: 'actions',
      header: '',
      renderCell: (row) =>
        row.media_type === 'track' ? (
          // The same D6 menu the row contextmenu opens (criterion 10 parity).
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
        ) : null,
    },
  ]

  if (loading) {
    return <Typography variant="body2">Loading…</Typography>
  }

  if (error !== null) {
    if (error.retryable) {
      return (
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={() => setRetryTick((tick) => tick + 1)}>
              Retry
            </Button>
          }
        >
          Music Assistant ({error.type}): {error.detail}
        </Alert>
      )
    }
    return (
      <Alert severity="error">
        Cannot browse ({error.type}): {error.detail}
      </Alert>
    )
  }

  return (
    <>
      <VirtualTable<BrowseRow>
        rows={rows ?? []}
        columns={columns}
        getRowKey={(row, index) => `${row.item_id}:${index}`}
        onRowClick={handleRowClick}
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

export default BrowseView
