// Unit-06 step 1: the rule-fields module cache (intent 4 D5) — the editor
// loads GET /playlists/rule-fields ONCE per page: concurrent consumers
// share the in-flight promise, a settled value is reused, and a FAILED
// fetch is not cached (the next call re-fetches, so the editor can retry).
// The payload type is unit-03's RuleFieldsCatalog (the wire mirror in
// ./types); the live endpoint is the source of truth (e2e criterion 9).

import { apiFetch } from './api'
import type { RuleFieldsCatalog } from './types'

let cached: Promise<RuleFieldsCatalog> | null = null

export function getRuleFieldsCatalog(): Promise<RuleFieldsCatalog> {
  if (cached === null) {
    cached = apiFetch<RuleFieldsCatalog>('/playlists/rule-fields').catch((error: unknown) => {
      // A failed attempt must stay retryable: drop the cache before the
      // rejection reaches (already-attached) consumers.
      cached = null
      throw error
    })
  }
  return cached
}

export function resetRuleFieldsCatalog(): void {
  cached = null
}
