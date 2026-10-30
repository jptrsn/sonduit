import { useEffect, useState } from 'react'
import type { MouseEvent } from 'react'
import MoreVert from '@mui/icons-material/MoreVert'
import { Alert, Button, IconButton, Menu, MenuItem, Typography } from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Artwork } from '../components/Artwork'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, apiFetch } from '../lib/api'
import { formatDuration } from '../lib/format'
import type { BrowseRow } from '../lib/types'

const EM_DASH = '—'

interface BrowseError {
  type: string
  detail: string
  retryable: boolean
}

// The path stack lives in the router (unit-04 D3): `/providers/:providerId`
// + `?path=…`. Parents are derived by stripping the last '/' segment of the
// current path — never from the fixture's `..` row (its top-level `path` is a
// fake "root"), so the up-navigation is computed, not read from the row.
function parentPath(path: string): string {
  const trimmed = path.replace(/\/+$/, '')
  const cut = trimmed.lastIndexOf('/')
  return cut < 0 ? path : trimmed.slice(0, cut + 1)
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
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)

  useEffect(() => {
    if (providerId === undefined) {
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    setRows(null)
    setMenuAnchor(null)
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

  // Provider top level: either the path-less route, or the explicit
  // `${providerId}://` level (where the tree lands on provider selection).
  const isTop = path === '' || path === `${providerId}://`

  const navigateTo = (target: string): void => {
    navigate(`/providers/${providerId}?path=${encodeURIComponent(target)}`)
  }

  const handleRowClick = (row: BrowseRow): void => {
    if (!row.is_folder) {
      return
    }
    if (row.name === '..') {
      // Up = current path minus its last '/' segment; the row's own `path`
      // is not trusted (the fixture's top-level `..` carries "root"). At the
      // top the `..` row is a no-op.
      if (isTop) {
        return
      }
      navigateTo(parentPath(path))
      return
    }
    if (row.path !== null) {
      navigateTo(row.path)
    }
  }

  const openPlaceholderMenu = (event: MouseEvent<HTMLElement>): void => {
    event.stopPropagation()
    setMenuAnchor(event.currentTarget)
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
          // Placeholder slot only — the actions themselves land in unit-05.
          <IconButton aria-label="row actions" size="small" onClick={openPlaceholderMenu}>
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
            setMenuAnchor(event.currentTarget as HTMLElement)
          }
        }}
      />
      <Menu anchorEl={menuAnchor} open={menuAnchor !== null} onClose={() => setMenuAnchor(null)}>
        <MenuItem disabled>Actions land in unit-05</MenuItem>
      </Menu>
    </>
  )
}

export default BrowseView
