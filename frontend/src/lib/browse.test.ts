import { describe, expect, it } from 'vitest'
import { parentBrowsePath } from './browse'

// Invariant 27 (review round 1 F2): the single shared parent-path helper
// behind BrowseView's `..` row and the providers tree's up-navigation. The
// slashless-parent rule is load-bearing — `spotify--s://artists/` (trailing
// separator) matches no MA browse path (mock answers 400 → 502) where
// `spotify--s://artists` answers 200 — and the `${providerId}://` boundary
// is the floor (the tree's top-level `..` must be a no-op, never "root").
describe('parentBrowsePath (invariant 27)', () => {
  it('returns null (no-op) at the provider top', () => {
    expect(parentBrowsePath('local--1', null)).toBeNull()
    expect(parentBrowsePath('local--1', '')).toBeNull()
    expect(parentBrowsePath('local--1', 'local--1://')).toBeNull()
  })

  it('strips the last segment without leaving a trailing separator', () => {
    expect(parentBrowsePath('local--1', 'local--1://Music')).toBe('local--1://')
    expect(parentBrowsePath('spotify--s', 'spotify--s://artists/A1')).toBe('spotify--s://artists')
    // One segment (+ stray trailing slash): the parent is the provider top,
    // exactly `${providerId}://` — no slash beyond `://`, and never null.
    expect(parentBrowsePath('spotify--s', 'spotify--s://artists/')).toBe('spotify--s://')
  })

  it('never falls below the `${providerId}://` boundary', () => {
    expect(parentBrowsePath('local--1', 'local--1://Music/')).toBe('local--1://')
    expect(parentBrowsePath('local--1', 'local--1://Music///')).toBe('local--1://')
    expect(parentBrowsePath('local--1', 'root')).toBe('local--1://')
  })
})
