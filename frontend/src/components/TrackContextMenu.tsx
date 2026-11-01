import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Menu,
  MenuItem,
  Radio,
  RadioGroup,
  Snackbar,
  TextField,
  Typography,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { PLAYLISTS_CHANGED_EVENT } from './PlaylistsDrawer'
import { PlayerPickerDialog } from './PlayerPickerDialog'
import { ApiError, ValidationErrors, apiFetch } from '../lib/api'
import type {
  BrowseRow,
  ItemPayload,
  PlaylistItemRow,
  PlaylistOut,
  PlaybackSelector,
  SearchRow,
  TrackRow,
} from '../lib/types'

// D6/US-07 (unit-05 step 5): the frozen cross-component seam for the
// add-to-existing flow — a successful POST /playlists/{id}/items carries the
// full updated membership in its 200 body, and that body is broadcast here so
// an OPEN PlaylistView of the target playlist REPLACES its rows (no extra
// GET). PlaylistView listens; the payload is `{ playlistId, items }`.
export const PLAYLIST_ITEMS_UPDATED_EVENT = 'sonduit:playlist-items-updated'

/** The track identity the two D6 flows POST verbatim (the ItemPayload). */
export interface TrackIdentity {
  provider: string
  provider_item_id: string
  title: string
  artist?: string | null
  album?: string | null
  duration?: number | null
  artwork_url?: string | null
}

// The frozen server-side name rule (backend/app/db/playlists.py
// _validate_name, 1–200 chars) mirrored as the client-side gate — the same
// rule as the PlaylistsDrawer create dialog: a blank or over-long name never
// leaves the dialog as a request.
const NAME_MIN = 1
const NAME_MAX = 200

// A standard pydantic 422 (ValidationErrors) carries detail[] entries, not
// one human string — no structured `detail` to surface, so the line is
// generic (the RatingStars/PlaylistsDrawer convention).
const GENERIC_FAILURE = 'Playlist action failed'

function failureMessage(err: unknown): string {
  if (err instanceof ValidationErrors) {
    return GENERIC_FAILURE
  }
  if (err instanceof ApiError) {
    return err.detail !== '' ? err.detail : err.type
  }
  return err instanceof Error ? err.message : String(err)
}

function nameIsValid(name: string): boolean {
  const trimmed = name.trim()
  return trimmed.length >= NAME_MIN && trimmed.length <= NAME_MAX
}

// D6: a Library/playlist row already carries the full ItemPayload — sent
// as-is (nulls included; the backend's ItemPayload accepts nulls). U4 adds
// `track_id`: the row's own id lets "Play on…" build a {track_id} selector;
// the two D6 POST bodies strip it again (toWireItem — D6 froze the wire
// shape to the seven fields verbatim).
export function payloadFromTrackRow(row: TrackRow): ItemPayload {
  return {
    track_id: row.id,
    provider: row.provider,
    provider_item_id: row.provider_item_id,
    title: row.title,
    artist: row.artist,
    album: row.album,
    duration: row.duration,
    artwork_url: row.artwork_url,
  }
}

// The frozen D6 wire shape: the seven identity fields, nothing else.
function toWireItem(item: ItemPayload): ItemPayload {
  return {
    provider: item.provider,
    provider_item_id: item.provider_item_id,
    title: item.title,
    artist: item.artist,
    album: item.album,
    duration: item.duration,
    artwork_url: item.artwork_url,
  }
}

// Browse track rows use their `track` candidate's fields (D6) — the seven
// identity fields only, never the candidate's mb_*/uri extras. A row without
// a candidate has no track identity → null → no menu.
export function payloadFromBrowseRow(row: BrowseRow): ItemPayload | null {
  const track = row.track
  if (track === null) {
    return null
  }
  return {
    provider: track.provider,
    provider_item_id: track.provider_item_id,
    title: track.title,
    artist: track.artist,
    album: track.album,
    duration: track.duration,
    artwork_url: track.artwork_url,
  }
}

// Search rows are the catalog path: a `track`-typed result carries its own
// seven identity fields (app/ma/models.py SearchResult — name IS the title,
// item_id IS the provider item id), and unlike browse there is no `track`
// candidate object. Any other media_type (artist/album/…) has no track
// identity → null → no menu (the same rule as payloadFromBrowseRow). U4
// criterion 1: Search-track rows get the three-action menu; the picker's
// provider+item_id selector (D2) is exactly the un-indexed-candidate form.
export function payloadFromSearchRow(row: SearchRow): ItemPayload | null {
  if (row.media_type !== 'track') {
    return null
  }
  return {
    provider: row.provider,
    provider_item_id: row.item_id,
    title: row.name,
    artist: row.artist,
    album: row.album,
    duration: row.duration,
    artwork_url: row.artwork_url,
  }
}

interface SnackbarState {
  severity: 'success' | 'error'
  message: string
  // Set only by the instant-create success: the Snackbar's "Open" action is
  // D6's navigation offer (the new playlist is selected by opening it).
  openPlaylistId: number | null
}

export interface TrackContextMenuProps {
  anchor: HTMLElement | null
  identity: ItemPayload | null
  onClose: () => void
}

// D6's two one-call flows, frozen: (1) instant create = ONE
// POST /playlists {name, is_smart: false, items: [identity]} → the (a)
// trigger indexes through the same round trip → drawer refetch through the
// frozen PLAYLISTS_CHANGED_EVENT seam + snackbar with the "Open" navigation
// offer; (2) add-to-existing = GET /playlists (statics only, the
// !is_smart filter — the 400 smart_playlist_readonly is unreachable from
// the UI) → ONE POST /playlists/{id}/items {items: [identity]} → drawer
// refetch + the items-updated broadcast. Re-adding an existing member is a
// server-side no-op (idempotent) — nothing special client-side. Errors
// (structured 400/404) surface the `detail` in an error Snackbar; a 422
// shows the generic line. The menu opens only with BOTH an anchor and an
// identity — a non-track row (null identity) gets no menu.
export function TrackContextMenu({
  anchor,
  identity,
  onClose,
}: TrackContextMenuProps) {
  const navigate = useNavigate()
  const open = anchor !== null && identity !== null
  const [createOpen, setCreateOpen] = useState(false)
  const [createName, setCreateName] = useState('')
  const [addOpen, setAddOpen] = useState(false)
  const [statics, setStatics] = useState<PlaylistOut[] | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [snackbar, setSnackbar] = useState<SnackbarState | null>(null)
  // The identity is SNAPSHOT when a menu item is clicked: the views'
  // onClose nulls the anchor/identity pair the moment the menu closes, and
  // the dialog outlives the menu (observed in e2e — submitting with the
  // nulled prop silently no-oped).
  const [flowIdentity, setFlowIdentity] = useState<ItemPayload | null>(null)
  // U4 "Play on…": the SAME snapshot discipline as flowIdentity — the views'
  // onClose nulls the anchor/identity pair when the menu closes, and the
  // picker outlives the menu, so the identity is captured on click.
  const [pickerIdentity, setPickerIdentity] = useState<ItemPayload | null>(null)
  // The D2 selector XOR the picker POSTs: rows that know their tracks-table
  // id (Library/playlist rows — payloadFromTrackRow) use {track_id}; browse
  // and search rows only have provider + item id.
  const pickerSelector: PlaybackSelector | null =
    pickerIdentity === null
      ? null
      : pickerIdentity.track_id !== undefined && pickerIdentity.track_id !== null
        ? { track_id: pickerIdentity.track_id }
        : { provider: pickerIdentity.provider, item_id: pickerIdentity.provider_item_id }

  // The add dialog fetches the owner's playlists on each open and lists ONLY
  // statics (!is_smart, split client-side — the drawer's split convention).
  useEffect(() => {
    if (!addOpen) {
      return
    }
    let cancelled = false
    setStatics(null)
    setSelectedId(null)
    apiFetch<PlaylistOut[]>('/playlists')
      .then((list) => {
        if (!cancelled) {
          setStatics(list.filter((playlist) => !playlist.is_smart))
        }
      })
      .catch((err: unknown) => {
        if (cancelled) {
          return
        }
        setAddOpen(false)
        setSnackbar({ severity: 'error', message: failureMessage(err), openPlaylistId: null })
      })
    return () => {
      cancelled = true
    }
  }, [addOpen])

  const openCreateDialog = (): void => {
    setCreateName('')
    setCreateOpen(true)
  }

  const submitCreate = async (event: FormEvent): Promise<void> => {
    event.preventDefault()
    const item = flowIdentity ?? identity
    if (item === null) {
      return
    }
    const name = createName.trim()
    // Client-side gate: blank/over-long never issues a request (the Create
    // button is disabled for exactly these; this is the second line).
    if (!nameIsValid(name)) {
      return
    }
    try {
      const created = await apiFetch<PlaylistOut>('/playlists', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ name, is_smart: false, items: [toWireItem(item)] }),
      })
      setCreateOpen(false)
      setCreateName('')
      // The drawer refetches through the frozen seam (track_count is
      // refetch truth — the (a) trigger's indexing is observed there and
      // in the Library, never locally bookkept).
      window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
      setSnackbar({
        severity: 'success',
        message: `Created “${created.name}”`,
        openPlaylistId: created.id,
      })
    } catch (err) {
      setSnackbar({ severity: 'error', message: failureMessage(err), openPlaylistId: null })
    }
  }

  const confirmAdd = async (): Promise<void> => {
    const item = flowIdentity ?? identity
    if (item === null || selectedId === null) {
      return
    }
    const playlistId = selectedId
    try {
      const items = await apiFetch<PlaylistItemRow[]>(`/playlists/${playlistId}/items`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ items: [toWireItem(item)] }),
      })
      setAddOpen(false)
      setSelectedId(null)
      window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
      // The 200 body IS the updated membership: broadcast it so an open
      // PlaylistView of this playlist replaces its rows without a GET.
      window.dispatchEvent(
        new CustomEvent(PLAYLIST_ITEMS_UPDATED_EVENT, { detail: { playlistId, items } }),
      )
      setSnackbar({ severity: 'success', message: 'Added to playlist', openPlaylistId: null })
    } catch (err) {
      setSnackbar({ severity: 'error', message: failureMessage(err), openPlaylistId: null })
    }
  }

  return (
    <>
      <Menu anchorEl={anchor} open={open} onClose={onClose}>
        <MenuItem
          onClick={() => {
            setFlowIdentity(identity)
            onClose()
            openCreateDialog()
          }}
        >
          New playlist with this track
        </MenuItem>
        <MenuItem
          onClick={() => {
            setFlowIdentity(identity)
            onClose()
            setAddOpen(true)
          }}
        >
          Add to playlist…
        </MenuItem>
        {/* U4: "Play on…" is ADDED — invariant 29: every row kind keeps the
            two D6 originals; kind-based gating is forbidden. */}
        <MenuItem
          onClick={() => {
            setPickerIdentity(identity)
            onClose()
          }}
        >
          Play on…
        </MenuItem>
      </Menu>

      <PlayerPickerDialog
        open={pickerIdentity !== null}
        onClose={() => setPickerIdentity(null)}
        selector={pickerSelector}
      />

      <Dialog open={createOpen} onClose={() => setCreateOpen(false)}>
        <form onSubmit={(event) => void submitCreate(event)}>
          <DialogTitle>New Static Playlist</DialogTitle>
          <DialogContent>
            <TextField
              autoFocus
              fullWidth
              size="small"
              label="Name"
              inputProps={{ 'aria-label': 'playlist name' }}
              value={createName}
              onChange={(event) => setCreateName(event.target.value)}
            />
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={!nameIsValid(createName)}>
              Create
            </Button>
          </DialogActions>
        </form>
      </Dialog>

      <Dialog open={addOpen} onClose={() => setAddOpen(false)}>
        <DialogTitle>Add to playlist</DialogTitle>
        <DialogContent>
          {statics === null ? (
            <Typography variant="body2">Loading playlists…</Typography>
          ) : statics.length === 0 ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1, py: 0.5 }}>
              <Typography variant="body2">No static playlists</Typography>
              {/* The empty-state create affordance: the same instant-create
                  dialog with the same identity. */}
              <Button
                size="small"
                variant="outlined"
                onClick={() => {
                  setAddOpen(false)
                  openCreateDialog()
                }}
              >
                Create playlist
              </Button>
            </Box>
          ) : (
            <RadioGroup
              value={selectedId === null ? '' : String(selectedId)}
              onChange={(event) => setSelectedId(Number(event.target.value))}
            >
              {statics.map((playlist) => (
                <FormControlLabel
                  key={playlist.id}
                  value={String(playlist.id)}
                  control={<Radio size="small" />}
                  label={playlist.name}
                />
              ))}
            </RadioGroup>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAddOpen(false)}>Cancel</Button>
          <Button disabled={selectedId === null} onClick={() => void confirmAdd()}>
            Add
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar
        open={snackbar !== null}
        autoHideDuration={5000}
        onClose={() => setSnackbar(null)}
      >
        {/* The navigation offer lives on the Alert's own action slot: MUI's
            Snackbar ignores its `action` prop when `children` is given. */}
        <Alert
          severity={snackbar?.severity ?? 'success'}
          onClose={() => setSnackbar(null)}
          action={
            snackbar !== null && snackbar.openPlaylistId !== null ? (
              <Button
                color="inherit"
                size="small"
                onClick={() => {
                  const playlistId = snackbar.openPlaylistId
                  setSnackbar(null)
                  if (playlistId !== null) {
                    navigate(`/playlists/${playlistId}`)
                  }
                }}
              >
                Open
              </Button>
            ) : undefined
          }
        >
          {snackbar?.message ?? ''}
        </Alert>
      </Snackbar>
    </>
  )
}

export default TrackContextMenu
