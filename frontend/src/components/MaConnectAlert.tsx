import { Alert, Link } from '@mui/material'

// U04's no-token warning, in its own component file because U05 swaps THIS alert
// for the Connect button ("keep the Alert in its own component so U05 changes one
// file" — unit-04 frozen contract). Nothing outside this file may restate the
// copy or the link target; StatusView only decides whether to render it.

// The docs live in the repository, not in the runtime image: the image ships
// backend/ plus /app/frontend/dist (app/Dockerfile's COPY lines, .dockerignore),
// so a repo-relative href would be a dead link under ingress. The GitHub blob URL
// is the one address that resolves from a browser inside HA, and the pin test
// (StatusView.test.tsx) asserts it still names docs/ma-auth.md.
export const MA_AUTH_DOCS_URL = 'https://github.com/jptrsn/sonduit/blob/develop/docs/ma-auth.md'

// The frozen Alert copy, verbatim. It names the option and where the token comes
// from (intent F5: MA Settings → Profile → long-lived access token), because this
// alert's whole job is answering "why is every command a ma_error".
export const MA_NOT_CONNECTED_COPY =
  'Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings → Profile → Long-lived access token)'

/** Rendered ONLY when GET /api/ma/status answered `token_source: "none"` — the
 * decision stays in StatusView so U05's Connect/Connected states replace this
 * one file and nothing else. */
export function MaConnectAlert() {
  return (
    <Alert severity="warning" data-testid="ma-not-connected-alert">
      {MA_NOT_CONNECTED_COPY}{' '}
      <Link
        href={MA_AUTH_DOCS_URL}
        target="_blank"
        rel="noopener"
        underline="always"
        data-testid="ma-auth-docs-link"
      >
        docs/ma-auth.md
      </Link>
    </Alert>
  )
}

export default MaConnectAlert
