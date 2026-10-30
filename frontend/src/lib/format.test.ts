import { describe, expect, it } from 'vitest'
import { formatDuration } from './format'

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
