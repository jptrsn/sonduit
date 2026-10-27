import '@testing-library/jest-dom/vitest'

// React Router 7's data router constructs `new Request(url, { signal })`
// on every navigation (createClientSideRequest). Under jsdom the signal
// comes from the jsdom realm and node's undici `Request` rejects a
// foreign-realm signal ("Expected signal ... instance of AbortSignal"),
// aborting every navigation. The routes under test carry no loaders, so
// react-router only reads back the fields it constructed
// (url/method/headers/signal) — this lenient stand-in keeps the realms
// aligned. Assigned directly (not vi.stubGlobal) because it must survive
// per-test `vi.unstubAllGlobals()` and cover navigation that happens in
// afterEach/teardown. Real fetch semantics are pinned per-test in
// src/lib/api.test.ts and exercised live by the Playwright e2e.
class RouterCompatibleRequest {
  readonly url: string
  readonly method: string
  readonly headers: Headers
  readonly signal: AbortSignal | null

  constructor(input: RequestInfo | URL, init: RequestInit = {}) {
    this.url = String(input)
    this.method = init.method ?? 'GET'
    this.headers = new Headers(init.headers)
    this.signal = (init.signal as AbortSignal | null) ?? null
  }
}

globalThis.Request = RouterCompatibleRequest as unknown as typeof Request
