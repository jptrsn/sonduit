import { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Divider,
  Typography,
} from '@mui/material'
import MaConnectAlert from '../components/MaConnectAlert'
import { ApiError, getMaStatus } from '../lib/api'
import type { MaStatus } from '../lib/types'

interface FetchError {
  type: string
  detail: string
}

function toFetchError(err: unknown): FetchError {
  if (err instanceof ApiError) {
    return { type: err.type, detail: err.detail }
  }
  return { type: 'error', detail: err instanceof Error ? err.message : String(err) }
}

// A value row of the card. `null` renders the em dash — the honest "not
// configured" (invariant 36's discipline): an empty string would read like an
// empty URL the backend would actually use.
const EM_DASH = '—'

function FactRow({ testId, label, value }: { testId: string; label: string; value: string }) {
  return (
    <Box sx={{ display: 'flex', gap: 1, py: 0.5 }} data-testid={`status-row-${testId}`}>
      <Typography variant="body2" color="text.secondary" sx={{ minWidth: 140 }}>
        {label}
      </Typography>
      <Typography variant="body2" sx={{ wordBreak: 'break-all' }} data-testid={`status-value-${testId}`}>
        {value}
      </Typography>
    </Box>
  )
}

// The Status page (#/status): the MA connection truth, read once per open from
// GET /api/ma/status. U05 added the sign-in/Connected states inside
// MaConnectAlert (the Connect button and the Disconnect action); this view's own
// shape — one fetch, Retry, no polling — is unchanged, except that a successful
// disconnect bumps the same retry tick so the new state is read back rather than
// assumed.
//
// Why it exists (app-distribution U04): a supervised install with no
// MA_ACCESS_TOKEN otherwise fails opaquely — every MA command surfaces as a
// generic ma_error. This page answers "will sonduit reach Music Assistant, and as
// what?" without touching MA (the route makes no MA call, so it still answers when
// MA is down — the exact case being diagnosed). docs/ma-auth.md records why a
// token is required at all; this view only states the observed state.
//
// State discipline: one plain apiFetch on mount + Retry, like StatsView. No
// polling (the values are process env, so they cannot change without a restart —
// the Retry button is the refresh), no CustomEvent (invariant 28's two events stay
// the only cross-component channel), and no identity header (invariant 25 —
// apiFetch never sets one).
export function StatusView() {
  const [status, setStatus] = useState<MaStatus | null>(null)
  const [error, setError] = useState<FetchError | null>(null)
  const [retryTick, setRetryTick] = useState(0)

  useEffect(() => {
    let cancelled = false
    // Clear on every (re)load so a Retry never shows the previous answer.
    setStatus(null)
    setError(null)
    getMaStatus()
      .then((next) => {
        if (!cancelled) {
          setStatus(next)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(toFetchError(err))
        }
      })
    return () => {
      cancelled = true
    }
  }, [retryTick])

  return (
    <Box sx={{ maxWidth: 720 }}>
      <Typography variant="subtitle1" component="h2" gutterBottom>
        Music Assistant connection
      </Typography>
      {status === null && error === null && <Typography variant="body2">Loading…</Typography>}
      {error !== null && (
        <Alert
          severity="error"
          data-testid="status-error"
          action={
            <Button color="inherit" size="small" onClick={() => setRetryTick((tick) => tick + 1)}>
              Retry
            </Button>
          }
        >
          Could not load the Music Assistant status ({error.type}): {error.detail}
        </Alert>
      )}
      {status !== null && error === null && (
        <Card variant="outlined" data-testid="ma-status-card">
          <CardContent>
            {/* U05's credential surface, in its own component file (U04's frozen
                "one file" rule). Which of its three states renders — and that
                token_source 'option' renders nothing — is maAlertState's decision,
                asserted in components/MaConnectAlert's pins; this view only owns
                the fetch and the refetch after a disconnect. */}
            <MaConnectAlert
              tokenSource={status.token_source}
              needsReauth={status.needs_reauth}
              onDisconnected={() => setRetryTick((tick) => tick + 1)}
            />
            <FactRow
              testId="token"
              label="Token"
              value={
                status.token_present
                  ? `present (${status.token_source})`
                  : `not set (${status.token_source})`
              }
            />
            <Divider />
            <FactRow testId="base-url" label="Base URL" value={status.base_url || EM_DASH} />
            <FactRow
              testId="stream-base-url"
              label="Stream base URL"
              value={status.stream_base_url ?? EM_DASH}
            />
          </CardContent>
        </Card>
      )}
    </Box>
  )
}

export default StatusView
