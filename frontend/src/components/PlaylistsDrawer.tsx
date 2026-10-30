import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import AddIcon from '@mui/icons-material/Add'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  List,
  ListItem,
  ListItemButton,
  ListItemText,
  Menu,
  MenuItem,
  Snackbar,
  TextField,
  Tooltip,
  Typography,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { ApiError, ValidationErrors, apiFetch } from '../lib/api'
import type { PlaylistOut } from '../lib/types'

// Frozen cross-component refresh seam (unit-05 step 3): every successful
// playlist mutation dispatches this event; the drawer (and, from step 5,
// the track context menu) listens/refetches on it.
export const PLAYLISTS_CHANGED_EVENT = 'sonduit:playlists-changed'

// The frozen server-side name rule (backend/app/db/playlists.py
// _validate_name, 1–200 chars) mirrored as the client-side gate: a blank or
// over-long name never leaves the dialog as a request.
const NAME_MIN = 1
const NAME_MAX = 200

// A standard pydantic 422 (ValidationErrors) carries detail[] entries, not
// one human string — no structured `detail` to surface, so the line is
// generic (the RatingStars convention).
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

function trackCountLabel(count: number): string {
  return `${count} track${count === 1 ? '' : 's'}`
}

// The selected playlist's id, read from the document hash (D1 hash routing:
// step 4's `/playlists/:playlistId` route writes exactly this hash; reading
// the hash — rather than useParams, which under App's own route sees no
// child params — is what keeps the highlight graceful before that route
// exists). Non-numeric or absent → no selection.
function selectedPlaylistId(hash: string): number | null {
  const match = /^#\/playlists\/(\d+)(?:[/?#]|$)/.exec(hash)
  return match?.[1] !== undefined ? Number(match[1]) : null
}

// D3/US-07 drawer sections (unit-05 step 3): the owner's playlists from ONE
// GET /playlists, split client-side by is_smart into Static/Smart sections;
// entries show name + track_count and navigate to /playlists/{id}; the
// per-section "New" affordance is static's name dialog (POST {name,
// is_smart: false}) — smart's is the unit-06 placeholder (disabled +
// tooltip, no dialog, no request); the per-entry overflow menu is
// Rename (PATCH {name}) / Delete (confirm, DELETE). Every successful
// mutation refetches the list through the PLAYLISTS_CHANGED_EVENT seam —
// track_count is refetch truth, never local bookkeeping.
export function PlaylistsDrawer() {
  const navigate = useNavigate()
  const [playlists, setPlaylists] = useState<PlaylistOut[] | null>(null)
  const [snackbar, setSnackbar] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [createName, setCreateName] = useState('')
  const [renameTarget, setRenameTarget] = useState<PlaylistOut | null>(null)
  const [renameName, setRenameName] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<PlaylistOut | null>(null)
  const [menu, setMenu] = useState<{ playlist: PlaylistOut; anchor: HTMLElement } | null>(null)
  const [hash, setHash] = useState(() => window.location.hash)

  const load = useCallback(async () => {
    try {
      setPlaylists(await apiFetch<PlaylistOut[]>('/playlists'))
    } catch (err) {
      setSnackbar(failureMessage(err))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  // The frozen seam: any successful mutation elsewhere (or here) refetches.
  useEffect(() => {
    const onChanged = () => {
      void load()
    }
    window.addEventListener(PLAYLISTS_CHANGED_EVENT, onChanged)
    return () => window.removeEventListener(PLAYLISTS_CHANGED_EVENT, onChanged)
  }, [load])

  // Highlight follows navigation even though the drawer never unmounts.
  useEffect(() => {
    const onHashChange = () => setHash(window.location.hash)
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const selectedId = selectedPlaylistId(hash)

  const dispatchChanged = () => {
    window.dispatchEvent(new CustomEvent(PLAYLISTS_CHANGED_EVENT))
  }

  const submitCreate = async (event: FormEvent): Promise<void> => {
    event.preventDefault()
    const name = createName.trim()
    // Client-side gate: blank/over-long never issues a request.
    if (!nameIsValid(name)) {
      return
    }
    try {
      await apiFetch<PlaylistOut>('/playlists', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ name, is_smart: false }),
      })
      setCreateOpen(false)
      setCreateName('')
      dispatchChanged()
    } catch (err) {
      setSnackbar(failureMessage(err))
    }
  }

  const submitRename = async (event: FormEvent): Promise<void> => {
    event.preventDefault()
    if (renameTarget === null) {
      return
    }
    const name = renameName.trim()
    if (!nameIsValid(name)) {
      return
    }
    try {
      await apiFetch(`/playlists/${renameTarget.id}`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ name }),
      })
      setRenameTarget(null)
      dispatchChanged()
    } catch (err) {
      setSnackbar(failureMessage(err))
    }
  }

  const confirmDelete = async (): Promise<void> => {
    if (deleteTarget === null) {
      return
    }
    try {
      await apiFetch(`/playlists/${deleteTarget.id}`, { method: 'DELETE' })
      setDeleteTarget(null)
      dispatchChanged()
    } catch (err) {
      setSnackbar(failureMessage(err))
    }
  }

  const renderEntry = (playlist: PlaylistOut) => (
    <ListItem
      key={playlist.id}
      disablePadding
      data-testid={`playlist-entry-${playlist.id}`}
      sx={{ display: 'block' }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center' }}>
        <ListItemButton
          selected={playlist.id === selectedId}
          onClick={() => navigate(`/playlists/${playlist.id}`)}
          sx={{ py: 0.25, minWidth: 0, flex: 1 }}
        >
          <ListItemText
            primary={playlist.name}
            secondary={trackCountLabel(playlist.track_count)}
            primaryTypographyProps={{ variant: 'body2', noWrap: true }}
            secondaryTypographyProps={{ variant: 'caption' }}
          />
        </ListItemButton>
        <IconButton
          size="small"
          aria-label={`playlist actions ${playlist.name}`}
          onClick={(event) => setMenu({ playlist, anchor: event.currentTarget })}
        >
          <MoreVertIcon fontSize="small" />
        </IconButton>
      </Box>
    </ListItem>
  )

  const staticEntries = (playlists ?? []).filter((playlist) => !playlist.is_smart)
  const smartEntries = (playlists ?? []).filter((playlist) => playlist.is_smart)

  return (
    <Box component="section" aria-label="Playlists" sx={{ px: 1, pb: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="subtitle2" component="h2" sx={{ pl: 1 }}>
          Static Playlists
        </Typography>
        <IconButton
          size="small"
          aria-label="new static playlist"
          onClick={() => {
            setCreateName('')
            setCreateOpen(true)
          }}
        >
          <AddIcon fontSize="small" />
        </IconButton>
      </Box>
      {playlists === null && (
        <Typography variant="body2" sx={{ pl: 1 }}>
          Loading playlists…
        </Typography>
      )}
      <List dense disablePadding aria-label="static playlists">
        {staticEntries.map(renderEntry)}
      </List>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mt: 1 }}>
        <Typography variant="subtitle2" component="h2" sx={{ pl: 1 }}>
          Smart Playlists
        </Typography>
        {/* D11/D3 (unit-05 step 3): the rule editor is unit-06 — placeholder
            only: disabled, no dialog, no request. The span keeps the Tooltip
            hoverable over a disabled button. */}
        <Tooltip title="Rule editor lands in unit-06">
          <span>
            <IconButton size="small" aria-label="new smart playlist" disabled>
              <AddIcon fontSize="small" />
            </IconButton>
          </span>
        </Tooltip>
      </Box>
      <List dense disablePadding aria-label="smart playlists">
        {smartEntries.map(renderEntry)}
      </List>

      <Menu
        anchorEl={menu?.anchor ?? null}
        open={menu !== null}
        onClose={() => setMenu(null)}
      >
        <MenuItem
          onClick={() => {
            if (menu !== null) {
              setRenameName(menu.playlist.name)
              setRenameTarget(menu.playlist)
            }
            setMenu(null)
          }}
        >
          Rename
        </MenuItem>
        <MenuItem
          onClick={() => {
            if (menu !== null) {
              setDeleteTarget(menu.playlist)
            }
            setMenu(null)
          }}
        >
          Delete
        </MenuItem>
      </Menu>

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

      <Dialog open={renameTarget !== null} onClose={() => setRenameTarget(null)}>
        <form onSubmit={(event) => void submitRename(event)}>
          <DialogTitle>Rename Playlist</DialogTitle>
          <DialogContent>
            <TextField
              autoFocus
              fullWidth
              size="small"
              label="Name"
              inputProps={{ 'aria-label': 'playlist name' }}
              value={renameName}
              onChange={(event) => setRenameName(event.target.value)}
            />
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setRenameTarget(null)}>Cancel</Button>
            <Button type="submit" disabled={!nameIsValid(renameName)}>
              Save
            </Button>
          </DialogActions>
        </form>
      </Dialog>

      <Dialog open={deleteTarget !== null} onClose={() => setDeleteTarget(null)}>
        <DialogTitle>Delete Playlist</DialogTitle>
        <DialogContent>
          <Typography variant="body2">Delete “{deleteTarget?.name}”?</Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleteTarget(null)}>Cancel</Button>
          <Button color="error" onClick={() => void confirmDelete()}>
            Delete
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar
        open={snackbar !== null}
        autoHideDuration={5000}
        onClose={() => setSnackbar(null)}
      >
        <Alert severity="error" onClose={() => setSnackbar(null)}>
          {snackbar ?? ''}
        </Alert>
      </Snackbar>
    </Box>
  )
}

export default PlaylistsDrawer
