import { afterEach, describe, expect, it, vi } from 'vitest'
import { stubFetch } from '../test/fetch-stub'
import { grammar422, kind400, ma502, ma503, playlist404, playlistsList } from '../test/fixtures'
import { ApiError, ValidationErrors, apiFetch, apiUrl, deriveApiBase } from './api'
import type { PlaylistOut } from './types'

const IDENTITY_HEADERS = [
  'x-remote-user-id',
  'x-remote-user-name',
  'x-remote-user-display-name',
  'authorization',
]

function setPathname(pathname: string) {
  window.history.pushState(null, '', pathname)
}

afterEach(() => {
  vi.unstubAllGlobals()
  setPathname('/')
})

// D1 table (criterion 3): the document pathname yields the API base.
describe('deriveApiBase', () => {
  it.each([
    ['/', ''],
    ['/library', ''],
    ['/api/sonduit', '/api/sonduit'],
    ['/api/sonduit/', '/api/sonduit'],
    ['/a/b/c/', '/a/b/c'],
  ])('deriveApiBase(%s) === %s', (input, expected) => {
    expect(deriveApiBase(input)).toBe(expected)
  })
})

describe('apiFetch URL composition (D1)', () => {
  it('composes apiBase + "/api" + path for the bare, prefixed and deep shapes', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))

    setPathname('/')
    await apiFetch('/providers')
    expect(calls[0]?.url).toBe('/api/providers')

    setPathname('/api/sonduit/')
    await apiFetch('/providers')
    expect(calls[1]?.url).toBe('/api/sonduit/api/providers')

    setPathname('/a/b/c')
    await apiFetch('/playlists')
    expect(calls[2]?.url).toBe('/a/b/c/api/playlists')
  })

  it('exposes the composition through apiUrl', () => {
    expect(apiUrl('/providers', '/')).toBe('/api/providers')
    expect(apiUrl('/providers', '/api/sonduit/')).toBe('/api/sonduit/api/providers')
    expect(apiUrl('/search?q=x', '/api/sonduit')).toBe('/api/sonduit/api/search?q=x')
  })
})

describe('apiFetch headers (D7)', () => {
  it('never sets an identity header across request shapes', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: [] }))

    setPathname('/')
    await apiFetch('/providers')
    setPathname('/api/sonduit/')
    await apiFetch('/playlists', { method: 'POST', body: '{}' })
    setPathname('/a/b/c/')
    await apiFetch('/search?q=x', { method: 'GET' })

    for (const call of calls) {
      const headers = new Headers((call.init.headers as HeadersInit | undefined) ?? {})
      for (const identity of IDENTITY_HEADERS) {
        expect(headers.has(identity), `${call.url} set ${identity}`).toBe(false)
      }
    }
  })
})

describe('apiFetch error parsing (frozen D7 shapes, criterion 4)', () => {
  it('parses a 404 {"error": {...}} into a typed ApiError with both fields', async () => {
    stubFetch(() => ({ status: 404, body: playlist404 }))
    const err = await apiFetch('/playlists/999').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('playlist_not_found')
    expect((err as ApiError).detail).toBe('playlist 999 not found')
  })

  it('parses a 503 ma_unavailable into a typed ApiError', async () => {
    stubFetch(() => ({ status: 503, body: ma503 }))
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('ma_unavailable')
    expect((err as ApiError).detail).toContain('connection refused')
  })

  it('parses a 502 ma_error into a typed ApiError', async () => {
    stubFetch(() => ({ status: 502, body: ma502 }))
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('ma_error')
  })

  it('parses a 400 kind error into a typed ApiError', async () => {
    stubFetch(() => ({ status: 400, body: kind400 }))
    const err = await apiFetch('/playlists', { method: 'POST' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('static_playlist_no_rules')
  })

  it('parses a 422 into ValidationErrors, preserving each entry input verbatim', async () => {
    stubFetch(() => ({ status: 422, body: grammar422 }))
    const err = await apiFetch('/playlists', { method: 'POST' }).catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ValidationErrors)
    const detail = (err as ValidationErrors).detail
    expect(detail).toHaveLength(1)
    expect(detail[0]?.type).toBe('value_error')
    expect(detail[0]?.loc).toEqual([])
    expect(detail[0]?.msg).toContain('badop')
    // The D5 422-surfacing contract: the failing rule node survives verbatim.
    expect(detail[0]?.input).toEqual({ field: 'title', op: 'badop', value: 'x' })
  })

  it('falls back to a generic ApiError for a non-structured error body', async () => {
    const fetchMock = vi.fn(async () => new Response('boom', { status: 500 }))
    vi.stubGlobal('fetch', fetchMock)
    const err = await apiFetch('/providers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('http_error')
    expect((err as ApiError).detail).toContain('500')
  })
})

describe('apiFetch happy path (criterion 5)', () => {
  it('round-trips a captured GET /playlists body as the frozen PlaylistOut[]', async () => {
    stubFetch(() => ({ status: 200, body: playlistsList }))
    setPathname('/api/sonduit/')
    const list: PlaylistOut[] = await apiFetch<PlaylistOut[]>('/playlists')
    expect(list).toHaveLength(1)
    const playlist: PlaylistOut = list[0] as PlaylistOut
    expect(playlist).toEqual({
      id: 1,
      name: 'Road Trip',
      is_smart: false,
      track_count: 0,
      created_at: '2026-10-27T14:13:37.261359Z',
      updated_at: '2026-10-27T14:13:37.261359Z',
    })
  })
})
