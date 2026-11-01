import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  ListItemButton,
  ListItemText,
  Snackbar,
  Typography,
} from '@mui/material'
import { ApiError, ValidationErrors, listPlayers, playOn } from '../lib/api'
import { setPlayerId } from '../lib/playbackSession'
import type { PlayerInfo, PlaybackSelector } from '../lib/types'

// Unit-04 step 2 (criteria 2/4): the "Play on…" player picker (leaf dialog —
// invariant 28: it publishes NO sonduit:* event). On open it fetches
// GET /players ONCE; rows are ListItemButtons, `available: false` rendered
// disabled with an "unavailable" caption. Selecting fires EXACTLY ONE
// POST /playback-plan/play (in-flight disable until settled); success closes
// and reports through this file's own Snackbar+Alert (the TrackContextMenu
// convention — the action, when any, lives on the Alert, not the Snackbar).
// Any failure — list load (502 ma_error) or play (player_not_found /
// playlist_not_found / ma_error) — surfaces `detail` and the dialog STAYS
// OPEN for retry; the retry affordance is closing and reopening (a fresh
// open re-fetches the list).

// A standard pydantic 422 (ValidationErrors) carries detail[] entries, not
// one human string — no structured `detail` to surface, so the line is
// generic (the RatingStars/PlaylistsDrawer convention).
const GENERIC_FAILURE = 'Playback failed'

function failureMessage(err: unknown): string {
  if (err instanceof ValidationErrors) {
    return GENERIC_FAILURE
  }
  if (err instanceof ApiError) {
    return err.detail !== '' ? err.detail : err.type
  }
  return err instanceof Error ? err.message : String(err)
}

interface SnackbarState {
  severity: 'success' | 'error'
  message: string
}

export interface PlayerPickerDialogProps {
  open: boolean
  onClose: () => void
  selector: PlaybackSelector | null
}

export function PlayerPickerDialog({ open, onClose, selector }: PlayerPickerDialogProps) {
  const [players, setPlayers] = useState<PlayerInfo[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [playingId, setPlayingId] = useState<string | null>(null)
  const [snackbar, setSnackbar] = useState<SnackbarState | null>(null)

  // Read at effect-time only, never a dep: the fetch is keyed on the
  // open-transition (once per open), and the parent's selector object must
  // not re-trigger it mid-open (the RuleEditorDialog preloadRef pattern).
  const selectorRef = useRef(selector)
  selectorRef.current = selector
  // The exactly-one-POST guard: survives same-tick double activation where a
  // re-render-driven disable has not landed yet.
  const inFlight = useRef(false)

  useEffect(() => {
    if (!open || selectorRef.current === null) {
      return
    }
    let cancelled = false
    setPlayers(null)
    setLoadError(null)
    setPlayingId(null)
    inFlight.current = false
    listPlayers()
      .then((list) => {
        if (!cancelled) {
          setPlayers(list)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoadError(failureMessage(err))
        }
      })
    return () => {
      cancelled = true
    }
  }, [open])

  const select = async (player: PlayerInfo): Promise<void> => {
    const active = selectorRef.current
    // ButtonBase only blocks activation through pointer-events (bypassable
    // by synthetic events), so the unavailable check is enforced HERE too —
    // an `available: false` row must never reach playOn.
    if (active === null || !player.available || inFlight.current) {
      return
    }
    inFlight.current = true
    setPlayingId(player.player_id)
    try {
      await playOn(active, player.player_id)
      // U5 unit-05 step 2 seam: the ONE sanctioned coupling (invariant 28 —
      // a module singleton write, NOT a sonduit:* event) to the NowPlayingBar.
      setPlayerId(player.player_id)
      setSnackbar({ severity: 'success', message: `Playing on “${player.name}”` })
      onClose()
    } catch (err) {
      // Criterion 4: the dialog stays open for retry (in-flight releases).
      setSnackbar({ severity: 'error', message: failureMessage(err) })
    } finally {
      inFlight.current = false
      setPlayingId(null)
    }
  }

  // Guard: an open picker with no selector renders no dialog and can never
  // fire playOn (the select() null-check above is the second line). The
  // Snackbar stays mounted regardless — the success close nulls the
  // selector with it (the TrackContextMenu pattern), and the report must
  // outlive the dialog.
  return (
    <>
      {selector !== null && (
        <Dialog open={open} onClose={onClose}>
          <DialogTitle>Play on…</DialogTitle>
          <DialogContent>
            {loadError !== null ? (
              // MA-down / list failure: surfaced per the Alert convention;
              // the dialog stays open (retry = close and reopen — a fresh
              // open re-fetches).
              <Alert severity="error">{loadError}</Alert>
            ) : players === null ? (
              <Typography variant="body2">Loading players…</Typography>
            ) : players.length === 0 ? (
              <Typography variant="body2">No players found</Typography>
            ) : (
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
                {players.map((player) => (
                  <ListItemButton
                    key={player.player_id}
                    disabled={!player.available || playingId !== null}
                    onClick={() => void select(player)}
                  >
                    <ListItemText
                      primary={player.name}
                      secondary={player.available ? undefined : 'unavailable'}
                    />
                  </ListItemButton>
                ))}
              </Box>
            )}
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>Cancel</Button>
          </DialogActions>
        </Dialog>
      )}

      <Snackbar open={snackbar !== null} autoHideDuration={5000} onClose={() => setSnackbar(null)}>
        {/* The action lives on the Alert's own action slot if ever needed:
            MUI's Snackbar ignores its `action` prop when `children` is
            given (the TrackContextMenu convention). */}
        <Alert severity={snackbar?.severity ?? 'success'} onClose={() => setSnackbar(null)}>
          {snackbar?.message ?? ''}
        </Alert>
      </Snackbar>
    </>
  )
}

export default PlayerPickerDialog
