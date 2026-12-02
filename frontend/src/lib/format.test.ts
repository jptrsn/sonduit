import { describe, expect, it } from 'vitest'
import { formatDuration, formatRelative } from './format'

// Unit-04 D4 duration column: the browse/library/search adapters render
// track durations as `m:ss`, null/undefined as an em dash (data gaps
// rendered, not hidden — intent "Data gaps" section).
describe('formatDuration', () => {
  it('formats seconds as m:ss', () => {
    expect(formatDuration(245)).toBe('4:05')
    expect(formatDuration(369)).toBe('6:09')
    expect(formatDuration(0)).toBe('0:00')
  })

  it('renders an em dash for null and undefined', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(undefined)).toBe('—')
  })
})

// Unit-05 (multi-user-ui-stats) build step 4: the relative-time formatter's
// minute/hour/day arms, UTC-ISO input, locale-independent output pinned. The
// arms are asserted against an INJECTED `now` — the values are pure integer
// arithmetic on UTC instants, so they hold in any TZ/locale and cannot drift
// with the wall clock. No new dependency (no date library).
describe('formatRelative', () => {
  const NOW = new Date('2026-12-02T12:00:00Z')

  it('renders the minute arm, with the singular for one minute', () => {
    expect(formatRelative('2026-12-02T11:59:00Z', NOW)).toBe('1 minute ago')
    expect(formatRelative('2026-12-02T11:47:00Z', NOW)).toBe('13 minutes ago')
    // Floors: 119 s is still "1 minute ago", and 59 s is "just now".
    expect(formatRelative('2026-12-02T11:58:01Z', NOW)).toBe('1 minute ago')
    expect(formatRelative('2026-12-02T11:59:01Z', NOW)).toBe('just now')
  })

  it('renders the hour arm, with the singular for one hour', () => {
    expect(formatRelative('2026-12-02T11:00:00Z', NOW)).toBe('1 hour ago')
    expect(formatRelative('2026-12-02T05:30:00Z', NOW)).toBe('6 hours ago')
    // The day boundary: 23 h 59 m is still hours, 24 h is days.
    expect(formatRelative('2026-12-01T12:01:00Z', NOW)).toBe('23 hours ago')
  })

  it('renders the day arm, unbounded (a 400-day-old row is still days)', () => {
    expect(formatRelative('2026-12-01T12:00:00Z', NOW)).toBe('1 day ago')
    expect(formatRelative('2026-11-02T12:00:00Z', NOW)).toBe('30 days ago')
    expect(formatRelative('2025-10-28T12:00:00Z', NOW)).toBe('400 days ago')
  })

  it('accepts the backend\'s stored stamp shape (invariant 16: fixed-width UTC with microseconds + Z)', () => {
    // 89.876 s floors to 1 minute — the microseconds do not round the arm up.
    expect(formatRelative('2026-12-02T11:58:30.123456Z', NOW)).toBe('1 minute ago')
    // 1 microsecond under the day boundary still floors to 1 day (86400 s).
    expect(formatRelative('2026-12-01T11:59:59.999999Z', NOW)).toBe('1 day ago')
  })

  it('is locale- and TZ-independent: the same instants read identically under any TZ/locale (UTC-ISO in)', () => {
    // The output is built from integer arithmetic on getTime() differences —
    // no Intl, no Date.toLocaleString — so the pinned strings above hold for
    // any host. This arm pins the future-unsafe path directly: a stamp with
    // an explicit offset parses to the same instant as the Z form.
    expect(formatRelative('2026-12-02T12:47:00+01:00', NOW)).toBe('13 minutes ago')
    // A future stamp (client clock ahead of the server) clamps to "just now"
    // rather than reading "-3 minutes ago".
    expect(formatRelative('2026-12-02T12:03:00Z', NOW)).toBe('just now')
  })

  it('renders an em dash for an unparseable stamp (data gaps rendered, not hidden)', () => {
    expect(formatRelative('not-a-date', NOW)).toBe('—')
    expect(formatRelative('', NOW)).toBe('—')
  })
})
