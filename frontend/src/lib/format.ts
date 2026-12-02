// Display formatters for the central table (unit-04 D4 adapters) and the
// stats history list (intent 9 U5/D6: a local relative-time formatter — no
// date library, per the no-new-dependency rule).

const EM_DASH = '—'

const SECONDS_PER_MINUTE = 60
const SECONDS_PER_HOUR = 3600
const SECONDS_PER_DAY = 86400

function pluralize(count: number, unit: string): string {
  return `${count} ${count === 1 ? unit : `${unit}s`} ago`
}

/**
 * UTC ISO stamp → locale-independent relative time ("12 minutes ago").
 *
 * Minute/hour/day arms only (intent 9 U5 build step 4): under a minute reads
 * "just now", then floor(minutes), floor(hours) below a day, floor(days)
 * from there — a 400-day-old row reads "400 days ago", which is what a
 * listening-history row wants (a date formatter already owns absolute dates
 * in the Library table). Pure integer arithmetic on the UTC instants, so
 * output never depends on the host locale or time zone; `now` is injectable
 * for the unit test's pinned arms. A stamp `Date` cannot parse (never
 * produced by the backend) renders the em dash — data gaps rendered, not
 * hidden.
 */
export function formatRelative(iso: string, now: Date = new Date()): string {
  const then = new Date(iso)
  if (Number.isNaN(then.getTime())) {
    return EM_DASH
  }
  const seconds = Math.max(0, Math.floor((now.getTime() - then.getTime()) / 1000))
  if (seconds < SECONDS_PER_MINUTE) {
    return 'just now'
  }
  if (seconds < SECONDS_PER_HOUR) {
    return pluralize(Math.floor(seconds / SECONDS_PER_MINUTE), 'minute')
  }
  if (seconds < SECONDS_PER_DAY) {
    return pluralize(Math.floor(seconds / SECONDS_PER_HOUR), 'hour')
  }
  return pluralize(Math.floor(seconds / SECONDS_PER_DAY), 'day')
}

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
