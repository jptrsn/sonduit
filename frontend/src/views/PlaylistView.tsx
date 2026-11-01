import { useCallback, useEffect, useState } from 'react'
import MoreVert from '@mui/icons-material/MoreVert'
import { Alert, Box, Button, IconButton, Menu, MenuItem, Snackbar, Typography } from '@mui/material'
import { useParams } from 'react-router-dom'
import { Artwork } from '../components/Artwork'
import { PlayerPickerDialog } from '../components/PlayerPickerDialog'
import { PLAYLISTS_CHANGED_EVENT } from '../components/PlaylistsDrawer'
import { RatingStars } from '../components/RatingStars'
import {
  PLAYLIST_ITEMS_UPDATED_EVENT,
  TrackContextMenu,
  payloadFromTrackRow,
} from '../components/TrackContextMenu'
import { VirtualTable } from '../components/VirtualTable'
import type { VirtualColumn } from '../components/VirtualTable'
import { ApiError, ValidationErrors, apiFetch } from '../lib/api'
import { formatDuration } from '../lib/format'
import type { ItemPayload, PlaylistItemRow, PlaylistOut } from '../lib/types'

const EM_DASH = '—'

interface FetchError {
  type: string
  detail: string
}

// A standard pydantic 422 (ValidationErrors) carries detail[] entries, not
// one human string — no structured `detail` to surface, so the line is
// generic (the RatingStars/PlaylistsDrawer convention).
const GENERIC_FAILURE = 'Playlist action failed'

function toFetchError(err: unknown): FetchError {
  if (err instanceof ApiError) {
    return { type: err.type, detail: err.detail }
  }
  return { type: 'error', detail: err instanceof Error ? err.message : String(err) }
}

function failureMessage(err: unknown): string {
  if (err instanceof ValidationErrors) {
    return GENERIC_FAILURE
  }
  if (err instanceof ApiError) {
    return err.detail !== '' ? err.detail : err.type
  }
  return err instanceof Error ? err.message : String(err)
}

// D4 playlist-items adapter name cell: title — artist — album, skipping
// null parts (the same em-dash join as the Library adapter).
function nameLabel(row: PlaylistItemRow): string {
  return [row.title, row.artist, row.album]
    .filter((part): part is string => part !== null && part !== '')
    .join(` ${EM_DASH} `)
}

// Central table over GET /playlists/{id} + GET /playlists/{id}/items
// (unit-05 step 4, criterion 6, D4/D7): position (1-based display of the
// dense 0-based `position`), artwork, title/artist/album, duration, plays,
// skips, RatingStars. STATIC rows only get the per-row overflow menu:
// Remove (DELETE → 204 → items refetch + PLAYLISTS_CHANGED_EVENT — the
// membership changed) and Move up / Move down (PATCH → the response IS the
// full re-densified list and REPLACES rows with no extra GET; the count is
// unchanged so the seam is NOT dispatched). SMART rows are read-only (D3):
// no actions column exists, so DELETE/PATCH are never issued for smart —
// the 400 smart_playlist_readonly is unreachable from this view. Mutation
// failures (404 playlist_item_not_found etc.) surface the structured
// `detail` in a Snackbar and leave the rows untouched.
export function PlaylistView() {
  const { playlistId } = useParams()
  const [detail, setDetail] = useState<(PlaylistOut & { rules?: unknown }) | null>(null)
  const [rows, setRows] = useState<PlaylistItemRow[] | null>(null)
  const [error, setError] = useState<FetchError | null>(null)
  const [snackbar, setSnackbar] = useState<string | null>(null)
  const [menu, setMenu] = useState<{ row: PlaylistItemRow; anchor: HTMLElement } | null>(null)
  // D6 context menu (right-click, static AND smart rows): the flows mutate
  // the TARGET playlist, never this row's membership — so smart's computed
  // membership is untouched and the context menu is allowed there (the
  // static-only REMOVE/MOVE item-actions menu stays exactly as-is).
  const [ctx, setCtx] = useState<{ anchor: HTMLElement; identity: ItemPayload } | null>(null)
  // U4 header "Play on…": the picker dialog for the WHOLE playlist (static
  // AND smart — the selector is {playlist_id}, membership kind irrelevant).
  const [pickerOpen, setPickerOpen] = useState(false)

  // Detail + items fetched in parallel (one effect keyed on the route
  // param); either failure lands in the load-time error branch.
  useEffect(() => {
    if (playlistId === undefined) {
      return
    }
    let cancelled = false
    setDetail(null)
    setRows(null)
    setError(null)
    Promise.all([
      apiFetch<PlaylistOut & { rules?: unknown }>(`/playlists/${playlistId}`),
      apiFetch<PlaylistItemRow[]>(`/playlists/${playlistId}/items`),
    ])
      .then(([loadedDetail, loadedItems]) => {
        if (cancelled) {
          return
        }
        setDetail(loadedDetail)
        setRows(loadedItems)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(toFetchError(err))
        }
      })
    return () => {
      cancelled = true
    }
  }, [playlistId])

  // D6's add-to flow broadcasts the POST /playlists/{id}/items 200 body (the
  // full updated membership): when it names the on-screen playlist, the body
  // REPLACES the rows — no extra GET.
  useEffect(() => {
    if (playlistId === undefined) {
      return
    }
    const onItemsUpdated = (event: Event): void => {
      const { detail } = event as CustomEvent<{ playlistId: number; items: PlaylistItemRow[] }>
      if (detail !== undefined && Number(detail.playlistId) === Number(playlistId)) {
        setRows(detail.items)
      }
    }
    window.addEventListener(PLAYLIST_ITEMS_UPDATED_EVENT, onItemsUpdated)
    return () => {
      window.removeEventListener(PLAYLIST_ITEMS_UPDATED_EVENT, onItemsUpdated)
    }
  }, [playlistId])

  const refetchItems = useCallback(async (): Promise<void> => {
    if (playlistId === undefined) {
      return
    }
    try {
      setRows(await apiFetch<PlaylistItemRow[]>(`/playlists/${playlistId}/items`))
    } catch (err) {
      setSnackbar(failureMessage(err))
    }
  }, [playlistId])

  const removeItem = useCallback(
    async (row: PlaylistItemRow): Promise<void> => {
      if (playlistId === undefined) {
        return
      }
      try {
        await apiFetch(`/playlists/${playlistId}/items/${row.id}`, { method: 'DELETE' })
        // 204 → refetch (the server's dense renumbering is the truth) and
        // refresh the drawer's track_count through the frozen seam.
        await refetchItems()
        window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
      } catch (err) {
        setSnackbar(failureMessage(err))
      }
    },
    [playlistId, refetchItems],
  )

  const moveItem = useCallback(
    async (row: PlaylistItemRow, position: number): Promise<void> => {
      if (playlistId === undefined) {
        return
      }
      try {
        // The PATCH body is the full updated (re-densified) list: it
        // REPLACES rows with no extra GET, and the membership count is
        // unchanged, so PLAYLISTS_CHANGED_EVENT is not dispatched.
        const updated = await apiFetch<PlaylistItemRow[]>(`/playlists/${playlistId}/items`, {
          method: 'PATCH',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ track_id: row.id, position }),
        })
        setRows(updated)
      } catch (err) {
        setSnackbar(failureMessage(err))
      }
    },
    [playlistId],
  )

  const isSmart = detail?.is_smart ?? false

  const columns: VirtualColumn<PlaylistItemRow>[] = [
    {
      id: 'position',
      header: '#',
      align: 'right',
      renderCell: (row) => row.position + 1,
    },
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
      renderCell: (row) => (
        <RatingStars trackId={row.id} rating={row.rating} interactive={!isSmart} />
      ),
    },
  ]
  if (!isSmart) {
    columns.push({
      id: 'actions',
      header: '',
      renderCell: (row) => (
        <IconButton
          size="small"
          aria-label={`item actions ${row.title}`}
          onClick={(event) => setMenu({ row, anchor: event.currentTarget })}
        >
          <MoreVert fontSize="small" />
        </IconButton>
      ),
    })
  }

  return (
    <>
      {detail === null && error === null && (
        <Typography variant="body2">Loading…</Typography>
      )}
      {error !== null && (
        <Alert severity="error">
          Could not load the playlist ({error.type}): {error.detail}
        </Alert>
      )}
      {detail !== null && error === null && (
        <>
          {/* U4: the header action row — the playlist-wide "Play on…"
              (both kinds; D6's per-row context menu is untouched). */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
            <Typography variant="h6">{detail.name}</Typography>
            <Button size="small" variant="outlined" onClick={() => setPickerOpen(true)}>
              Play on…
            </Button>
          </Box>
          {isSmart && (
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              smart — computed membership
            </Typography>
          )}
          {rows !== null && (
            <>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                {`${rows.length} track${rows.length === 1 ? '' : 's'}`}
              </Typography>
              <VirtualTable<PlaylistItemRow>
                rows={rows}
                columns={columns}
                getRowKey={(row) => row.id}
                onRowContextMenu={(row, _index, event) => {
                  setCtx({ anchor: event.currentTarget as HTMLElement, identity: payloadFromTrackRow(row) })
                }}
              />
            </>
          )}
        </>
      )}
      <TrackContextMenu
        anchor={ctx?.anchor ?? null}
        identity={ctx?.identity ?? null}
        onClose={() => setCtx(null)}
      />
      <PlayerPickerDialog
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        selector={detail === null ? null : { playlist_id: detail.id }}
      />
      <Menu anchorEl={menu?.anchor ?? null} open={menu !== null} onClose={() => setMenu(null)}>
        <MenuItem
          onClick={() => {
            if (menu === null) {
              return
            }
            const target = menu.row
            setMenu(null)
            void removeItem(target)
          }}
        >
          Remove
        </MenuItem>
        <MenuItem
          disabled={menu === null || menu.row.position === 0}
          onClick={() => {
            if (menu === null) {
              return
            }
            const target = menu.row
            setMenu(null)
            void moveItem(target, target.position - 1)
          }}
        >
          Move up
        </MenuItem>
        <MenuItem
          disabled={menu === null || rows === null || menu.row.position >= rows.length - 1}
          onClick={() => {
            if (menu === null) {
              return
            }
            const target = menu.row
            setMenu(null)
            void moveItem(target, target.position + 1)
          }}
        >
          Move down
        </MenuItem>
      </Menu>
      <Snackbar open={snackbar !== null} autoHideDuration={5000} onClose={() => setSnackbar(null)}>
        <Alert severity="error" onClose={() => setSnackbar(null)}>
          {snackbar ?? ''}
        </Alert>
      </Snackbar>
    </>
  )
}

export default PlaylistView
