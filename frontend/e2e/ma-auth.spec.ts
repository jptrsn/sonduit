import { expect, test } from '@playwright/test'
import type { APIRequestContext } from '@playwright/test'

// App-distribution U05: the MA sign-in states on the real stack, in both ingress
// shapes.
//
// Nothing here stubs the sign-in: the browser drives the frozen routes against the
// real uvicorn app and the standalone mock MA (scripts/start-e2e.mjs), so the
// redirect chain, the auth/token/create exchange, the stored row and the SPA's
// three states are exercised end to end. The mock MA mints a deterministic token
// for ANY Bearer value (backend/tests/ma_fixtures.py), which is what makes the
// exchange reproducible without a real MA — the command SHAPE is pinned against
// music-assistant/client 1.8.1 by the backend tests, never against this mock.
//
// State hygiene (playwright.config.ts: one worker, a SHARED SQLite file, spec
// files in alphabetical order — this file runs FIRST, before ma-status.spec.ts):
// every test disconnects before and after, so the harness always returns to the
// token_source "none" arm that ma-status.spec.ts depends on. Without this the
// stored row would flip that spec's warning arm.
//
// The needs_reauth arm is deliberately NOT driven here: it needs MA to refuse a
// token it previously accepted, which the standalone mock (one shared default
// instance) cannot express without mutating state the other specs use. It is
// pinned in frontend/src/components/MaConnectAlert.test.tsx and, at the route
// boundary, in backend/tests/test_ma_auth_api.py.

interface Shape {
  name: string
  path: string
  headers: Record<string, string>
}

const SHAPES: Shape[] = [
  { name: 'bare', path: '/', headers: {} },
  {
    name: 'prefixed',
    path: '/api/sonduit/',
    headers: { 'X-Ingress-Path': '/api/sonduit' },
  },
]

// start-e2e.mjs's harness values: MA_BASE_URL is the mock MA, whose login page the
// redirect must target (the mock serves only POST /api, so the browser's landing is
// its 404 — the URL, not the page, is the assertion).
const MOCK_MA_PORT = 12291
const APP_HOST = 'http://127.0.0.1:18099'
const CONNECT_LABEL = 'Connect to Music Assistant'

const apiPath = (shape: Shape, suffix: string): string => `${shape.path}api${suffix}`

async function disconnect(shape: Shape, request: APIRequestContext): Promise<void> {
  await request.fetch(apiPath(shape, '/ma/auth/disconnect'), {
    method: 'POST',
    maxRedirects: 0,
    headers: shape.headers,
  })
}

/** Follow the frozen login redirect by hand (maxRedirects: 0) and return its URL. */
async function loginRedirect(shape: Shape, request: APIRequestContext): Promise<URL> {
  const response = await request.fetch(apiPath(shape, '/ma/auth/login'), {
    maxRedirects: 0,
    headers: shape.headers,
  })
  expect(response.status()).toBe(302)
  return new URL(response.headers().location)
}

for (const shape of SHAPES) {
  test.describe(`MA sign-in — ingress shape: ${shape.name}`, () => {
    test.use(shape.headers ? { extraHTTPHeaders: shape.headers } : {})

    test('Connect renders and navigates to MA login carrying return_url + device_name', async ({
      page,
      request,
    }) => {
      await disconnect(shape, request)

      await page.goto(`${shape.path}#/status`)
      await expect(page.getByTestId('ma-not-connected-alert')).toBeVisible()
      const button = page.getByTestId('ma-connect-button')
      await expect(button).toHaveText(CONNECT_LABEL)
      await expect(page.getByTestId('ma-auth-docs-link')).toHaveAttribute(
        'href',
        /docs\/ma-auth\.md$/,
      )

      // The frozen redirect (intent F6): MA's login page, query exactly
      // {return_url, device_name: 'sonduit'}. The ingress prefix must survive INTO
      // return_url, or the callback would 404 under ingress (invariant 14).
      const target = await loginRedirect(shape, request)
      expect(target.origin).toBe(`http://127.0.0.1:${MOCK_MA_PORT}`)
      expect(target.pathname).toBe('/login')
      expect([...target.searchParams.keys()]).toEqual(['return_url', 'device_name'])
      expect(target.searchParams.get('device_name')).toBe('sonduit')

      const returnUrl = new URL(target.searchParams.get('return_url') ?? '')
      expect(returnUrl.origin).toBe(APP_HOST)
      expect(returnUrl.pathname).toBe(apiPath(shape, '/ma/auth/callback'))
      expect([...returnUrl.searchParams.keys()]).toEqual(['state'])
      expect(returnUrl.searchParams.get('state')).toMatch(/^[A-Za-z0-9_-]{20,}$/)

      // And the button really navigates the browser there (the mock serves no
      // /login, so the landing URL is the observable).
      await Promise.all([
        page.waitForURL(new RegExp(`127\\.0\\.0\\.1:${MOCK_MA_PORT}/login\\?`)),
        button.click(),
      ])
      await disconnect(shape, request)
    })

    test('a completed sign-in shows Connected with created_at; Disconnect returns to Connect', async ({
      page,
      request,
    }) => {
      await disconnect(shape, request)

      // The browser side of the flow, through the frozen routes only: login → (MA's
      // login page, which no test browser can complete here) → callback with MA's
      // session token. The state is the one the login route just issued.
      const target = await loginRedirect(shape, request)
      const state = new URL(
        target.searchParams.get('return_url') ?? '',
      ).searchParams.get('state')
      expect(state, 'the login redirect must issue a state').toBeTruthy()

      const callback = await request.fetch(
        `${apiPath(shape, '/ma/auth/callback')}?${new URLSearchParams({
          state: state as string,
          code: 'e2e-session-token',
        })}`,
        { maxRedirects: 0, headers: shape.headers },
      )
      // 302 back to the panel root (prefix included), and no token material in it.
      expect(callback.status()).toBe(302)
      expect(callback.headers().location).toBe(
        shape.path === '/' ? `${APP_HOST}/` : `${APP_HOST}${shape.path}`,
      )
      expect(callback.headers().location).not.toContain('e2e-session-token')

      const credentialRequests: string[] = []
      page.on('request', (sent) => {
        const url = new URL(sent.url())
        if (url.pathname.endsWith('/api/ma/auth/credential')) credentialRequests.push(url.pathname)
      })

      await page.goto(`${shape.path}#/status`)
      await expect(page.getByTestId('ma-connected-alert')).toBeVisible()
      await expect(page.getByTestId('ma-credential-created-at')).toHaveText(
        /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/,
      )
      await expect(page.getByTestId('status-value-token')).toHaveText('present (signin)')
      // Harness sanity: the stamp came from the frozen route, under the prefix when
      // the panel is served under the prefix.
      expect(credentialRequests).toEqual([apiPath(shape, '/ma/auth/credential')])

      await page.getByTestId('ma-disconnect-button').click()
      await expect(page.getByTestId('ma-not-connected-alert')).toBeVisible()
      await expect(page.getByTestId('status-value-token')).toHaveText('not set (none)')
    })

    test('an unknown state is a 400 whose body carries no token material', async ({ request }) => {
      const response = await request.fetch(
        `${apiPath(shape, '/ma/auth/callback')}?${new URLSearchParams({
          state: 'never-issued-state-value',
          code: 'a-session-token-that-must-not-echo',
        })}`,
        { maxRedirects: 0, headers: shape.headers },
      )
      expect(response.status()).toBe(400)
      const body = await response.text()
      expect(body).toContain('ma_auth_failed')
      expect(body).not.toContain('a-session-token-that-must-not-echo')
      expect(body).not.toContain('never-issued-state-value')
    })
  })
}
