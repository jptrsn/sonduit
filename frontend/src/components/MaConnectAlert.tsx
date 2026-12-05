import { useEffect, useState } from 'react'
import { Alert, Box, Button, Link, Typography } from '@mui/material'
import { getMaCredential, maLoginUrl, postMaDisconnect } from '../lib/api'
import type { MaStatus } from '../lib/types'

// The Status page's MA credential surface. It lives in its own component file
// because U04's frozen contract said "keep the Alert in its own component so U05
// changes one file" — this IS that file, and it is the only place the copy and the
// link target are stated. StatusView decides whether to render it and refetches the
// status after a state change; the three-state decision itself is `maAlertState`.

// The docs live in the repository, not in the runtime image: the image ships
// backend/ plus /app/frontend/dist (app/Dockerfile's COPY lines, .dockerignore),
// so a repo-relative href would be a dead link under ingress. The GitHub blob URL
// is the one address that resolves from a browser inside HA, and the pin tests
// assert it still names docs/ma-auth.md.
export const MA_AUTH_DOCS_URL = 'https://github.com/jptrsn/sonduit/blob/develop/docs/ma-auth.md'

// U04's frozen Alert copy, verbatim. It names the option and where the token comes
// from (intent F5: MA Settings → Profile → long-lived access token), because this
// alert's whole job is answering "why is every command a ma_error".
export const MA_NOT_CONNECTED_COPY =
  'Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings → Profile → Long-lived access token)'

// U05's re-entry copy. Deliberately NOT the sentence above: that one blames a
// missing option, and an option-managed token never reaches this arm (the backend
// keeps needs_reauth false whenever the credential is the option's).
export const MA_NEEDS_REAUTH_COPY =
  'Music Assistant refused the stored sign-in credential — sign in again'

// U05's Connected copy, beside the created_at stamp (the reader's evidence of
// WHICH sign-in this is — the token value itself is never returned by any GET).
export const MA_CONNECTED_COPY = 'Connected to Music Assistant by in-app sign-in'

export const MA_CONNECT_LABEL = 'Connect to Music Assistant'
export const MA_DISCONNECT_LABEL = 'Disconnect'

export type MaAlertState = 'connect' | 'reauth' | 'connected' | 'hidden'

/** The state to render, from the status route's two behavioural fields.
 * `token_source === 'option'` renders nothing: that credential is the operator's,
 * and this surface has no action for it (offering Connect there would mislead —
 * the same reason the backend never sets needs_reauth for it). */
export function maAlertState(status: Pick<MaStatus, 'token_source' | 'needs_reauth'>): MaAlertState {
  if (status.needs_reauth) return 'reauth'
  if (status.token_source === 'none') return 'connect'
  if (status.token_source === 'signin') return 'connected'
  return 'hidden'
}

interface Props {
  tokenSource: MaStatus['token_source']
  needsReauth: boolean
  /** Called after a successful disconnect so the parent refetches the status. */
  onDisconnected?: () => void
}

export function MaConnectAlert({ tokenSource, needsReauth, onDisconnected }: Props) {
  const state = maAlertState({ token_source: tokenSource, needs_reauth: needsReauth })
  const [createdAt, setCreatedAt] = useState<string | null>(null)
  const [disconnectError, setDisconnectError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // The stamp belongs to the Connected arm only, so the other arms issue no extra
  // request (StatusView's "exactly one status fetch on open" pin stays true).
  useEffect(() => {
    if (state !== 'connected') return
    let cancelled = false
    getMaCredential()
      .then((credential) => {
        if (!cancelled) setCreatedAt(credential.created_at)
      })
      .catch(() => {
        // Display data only: existence already came from the status route, so an
        // unreadable stamp is an em dash rather than an error arm.
        if (!cancelled) setCreatedAt(null)
      })
    return () => {
      cancelled = true
    }
  }, [state])

  if (state === 'hidden') return null

  if (state === 'connected') {
    return (
      <Alert
        severity="success"
        sx={{ mb: 2 }}
        data-testid="ma-connected-alert"
        action={
          <Button
            color="inherit"
            size="small"
            disabled={busy}
            data-testid="ma-disconnect-button"
            onClick={() => {
              setBusy(true)
              setDisconnectError(null)
              postMaDisconnect()
                .then(() => {
                  setBusy(false)
                  onDisconnected?.()
                })
                .catch((err: unknown) => {
                  setBusy(false)
                  setDisconnectError(err instanceof Error ? err.message : String(err))
                })
            }}
          >
            {MA_DISCONNECT_LABEL}
          </Button>
        }
      >
        {MA_CONNECTED_COPY}{' '}
        <Typography component="span" variant="body2" data-testid="ma-credential-created-at">
          {createdAt ?? '—'}
        </Typography>{' '}
        <DocsLink />
        {disconnectError !== null && (
          <Box component="span" data-testid="ma-disconnect-error">
            {' '}
            {disconnectError}
          </Box>
        )}
      </Alert>
    )
  }

  return (
    <Alert
      severity="warning"
      sx={{ mb: 2 }}
      data-testid={state === 'reauth' ? 'ma-needs-reauth-alert' : 'ma-not-connected-alert'}
    >
      {state === 'reauth' ? MA_NEEDS_REAUTH_COPY : MA_NOT_CONNECTED_COPY}{' '}
      <Button
        color="inherit"
        size="small"
        data-testid="ma-connect-button"
        onClick={() => {
          // Navigation, not a fetch: the login route answers 302 to MA's own login
          // page, so the browser must follow it. apiUrl carries the ingress prefix
          // (invariant 14), pinned in lib/api.test.ts.
          window.location.href = maLoginUrl()
        }}
      >
        {MA_CONNECT_LABEL}
      </Button>{' '}
      <DocsLink />
    </Alert>
  )
}

function DocsLink() {
  return (
    <Link
      href={MA_AUTH_DOCS_URL}
      target="_blank"
      rel="noopener"
      underline="always"
      data-testid="ma-auth-docs-link"
    >
      docs/ma-auth.md
    </Link>
  )
}

export default MaConnectAlert
