import { useEffect, useRef, useState } from 'react'
import PauseIcon from '@mui/icons-material/Pause'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import SkipNextIcon from '@mui/icons-material/SkipNext'
import SkipPreviousIcon from '@mui/icons-material/SkipPrevious'
import { Alert, Box, Button, IconButton, Paper, Typography } from '@mui/material'
import Artwork from './Artwork'
import { ApiError, ValidationErrors, playerCmd } from '../lib/api'
import { useQueuePoll } from '../lib/useQueuePoll'
import type { PlayerCommand, QueueSnapshotMirror } from '../lib/types'

// NowPlayingBar (unit 05 step 2, criteria 2/3): fixed-bottom Paper fed by
// useQueuePoll (sonduit ONLY, POLL_INTERVAL_MS — no MA/HA socket), the
// three whitelisted transport commands (play_pause / next / previous — the
// whitelist IS the control surface per spec §1/D8.4). The bar NEVER lies:
// with no player, or no queue (IDLE / current_item null after a successful
// poll) it renders nothing at all. Controls POST, then the bar renders
// from the POST RESPONSE (optimistic-free); in-flight disables all three
// until settled; any error (poll or command) shows the inline Alert +
// Retry (the LibraryView convention) with controls disabled.
//
// NOT an event channel (invariant 28): no window publish/subscribe here —
// the playerId arrives as a plain prop from the App shell (the ONE
// sanctioned coupling is the playbackSession singleton). Grep-pinned as a
// real assertion in NowPlayingBar.test.tsx.

const EM_DASH = '—'

// Above the AppBar (1100), below the Snackbar (1400) — simple and fixed.
const BAR_Z_INDEX = 1200

function failureMessage(err: Error): string {
  if (err instanceof ValidationErrors) {
    return 'Playback command failed'
  }
  if (err instanceof ApiError) {
    return err.detail !== '' ? err.detail : err.type
  }
  return err.message
}

// The bar never shows an unobserved state: nothing until a successful poll
// (or command response) shows an actual playing/paused item. The IDLE
// comparison is CASE-INSENSITIVE (review F1): the wire's value is lowercase
// 'idle' (backend/app/playback/session.py — never the spec text's 'IDLE'),
// so a case-sensitive 'IDLE' check was dead code; toLowerCase keeps the
// guard true against either casing.
function queueVisible(snapshot: QueueSnapshotMirror | null): snapshot is QueueSnapshotMirror {
  return (
    snapshot !== null && snapshot.state.toLowerCase() !== 'idle' && snapshot.current_item !== null
  )
}

export interface NowPlayingBarProps {
  playerId: string | null
}

export function NowPlayingBar({ playerId }: NowPlayingBarProps) {
  const { snapshot: polled, error: pollError, retry } = useQueuePoll(playerId)
  const [snapshot, setSnapshot] = useState<QueueSnapshotMirror | null>(null)
  const [cmdError, setCmdError] = useState<Error | null>(null)
  const [inFlight, setInFlight] = useState(false)
  // Same-tick double activation lands before the re-render-driven disable,
  // so the guard is a ref (the PlayerPickerDialog pattern).
  const inFlightRef = useRef(false)

  useEffect(() => {
    setSnapshot(polled)
  }, [polled])
  useEffect(() => {
    setCmdError(null)
    setInFlight(false)
    inFlightRef.current = false
  }, [playerId])

  const send = async (action: PlayerCommand): Promise<void> => {
    if (playerId === null || inFlightRef.current) {
      return
    }
    inFlightRef.current = true
    setInFlight(true)
    try {
      const next = await playerCmd(playerId, action)
      setSnapshot(next)
      setCmdError(null)
    } catch (err) {
      setCmdError(err instanceof Error ? err : new Error(String(err)))
    } finally {
      inFlightRef.current = false
      setInFlight(false)
    }
  }

  const onRetry = (): void => {
    setCmdError(null)
    retry()
  }

  const error = pollError ?? cmdError
  if (playerId === null || (error === null && !queueVisible(snapshot))) {
    return null
  }
  const item = queueVisible(snapshot) ? snapshot.current_item : null
  const disabled = inFlight || error !== null

  return (
    <Paper
      data-testid="now-playing-bar"
      elevation={6}
      sx={{
        position: 'fixed',
        bottom: 0,
        left: 0,
        right: 0,
        zIndex: BAR_Z_INDEX,
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        px: 2,
        py: 1,
        boxSizing: 'border-box',
      }}
    >
      {item !== null && (
        <>
          <Artwork src={item.artwork_url} alt={item.title ?? ''} size={40} />
          <Box sx={{ flexGrow: 1, minWidth: 0 }}>
            <Typography variant="subtitle2" noWrap>
              {item.title ?? EM_DASH}
            </Typography>
            <Typography variant="body2" color="text.secondary" noWrap>
              {item.artist ?? EM_DASH}
            </Typography>
          </Box>
        </>
      )}
      {error !== null && (
        <Alert
          severity="error"
          sx={{ flexGrow: 1 }}
          action={
            <Button color="inherit" size="small" onClick={onRetry}>
              Retry
            </Button>
          }
        >
          {failureMessage(error)}
        </Alert>
      )}
      <IconButton aria-label="Previous" disabled={disabled} onClick={() => void send('previous')}>
        <SkipPreviousIcon titleAccess="Previous" />
      </IconButton>
      <IconButton
        aria-label="Play/Pause"
        disabled={disabled}
        onClick={() => void send('play_pause')}
      >
        {snapshot?.state === 'playing' ? (
          <PauseIcon titleAccess="Pause" />
        ) : (
          <PlayArrowIcon titleAccess="Play" />
        )}
      </IconButton>
      <IconButton aria-label="Next" disabled={disabled} onClick={() => void send('next')}>
        <SkipNextIcon titleAccess="Next" />
      </IconButton>
    </Paper>
  )
}

export default NowPlayingBar
