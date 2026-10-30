// Display formatters for the central table (unit-04 D4 adapters).

const EM_DASH = '—'

/** Seconds → `m:ss` with unbounded minutes (245 → "4:05"); null/undefined → "—". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) {
    return EM_DASH
  }
  const total = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(total / 60)
  const remainder = total % 60
  return `${minutes}:${String(remainder).padStart(2, '0')}`
}
