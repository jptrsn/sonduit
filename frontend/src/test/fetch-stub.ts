import { vi } from 'vitest'

export interface FetchCall {
  url: string
  init: RequestInit
}

export interface StubResponse {
  status: number
  body: unknown
}

/**
 * Per-test fetch stub — D9 excludes msw and any http client, so fetch is
 * stubbed with `vi.stubGlobal` (the unit spec's named mechanism). Recorded
 * calls are inspectable for URL-composition and header assertions.
 */
export function stubFetch(respond: (url: string, callIndex: number) => StubResponse) {
  const calls: FetchCall[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    calls.push({ url, init: init ?? {} })
    const { status, body } = respond(url, calls.length - 1)
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls }
}
