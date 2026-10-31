// Unit-06 step 1 (criterion 5): the rule-fields module cache — ONE
// GET /playlists/rule-fields (intent 4 D5: "the editor loads
// GET /playlists/rule-fields once (module cache)"), concurrent consumers
// share the in-flight promise, a settled value is reused, and a failed
// fetch is NOT cached (retryable). Guards: intent 4 D5 (catalog is the
// single source of truth).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubFetch } from '../test/fetch-stub'
import { cloneRuleFieldsFixture, ruleFieldsFixture } from '../test/rule-fields.fixture'
import { ApiError } from './api'
import { getRuleFieldsCatalog, resetRuleFieldsCatalog } from './catalog'
import type { RuleFieldsCatalog } from './types'

const RULE_FIELDS_URL = '/api/playlists/rule-fields'

beforeEach(() => {
  resetRuleFieldsCatalog()
})

afterEach(() => {
  resetRuleFieldsCatalog()
  vi.unstubAllGlobals()
})

describe('getRuleFieldsCatalog (criterion 5 — module singleton)', () => {
  it('resolves the fixture catalog from exactly one GET /playlists/rule-fields', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: cloneRuleFieldsFixture() }))
    const catalog = await getRuleFieldsCatalog()
    expect(calls).toHaveLength(1)
    expect(calls[0]!.url).toBe(RULE_FIELDS_URL)
    expect(catalog).toEqual(ruleFieldsFixture)
  })

  it('serves two concurrent consumers from ONE in-flight call, same resolved object', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: cloneRuleFieldsFixture() }))
    const [a, b] = await Promise.all([getRuleFieldsCatalog(), getRuleFieldsCatalog()])
    expect(calls).toHaveLength(1)
    expect(a).toBe(b)
    expect(a).toEqual(ruleFieldsFixture)
  })

  it('reuses the settled cache on later calls (still one network call)', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: cloneRuleFieldsFixture() }))
    const first = await getRuleFieldsCatalog()
    const second = await getRuleFieldsCatalog()
    const third = await getRuleFieldsCatalog()
    expect(calls).toHaveLength(1)
    expect(second).toBe(first)
    expect(third).toBe(first)
  })

  it('surfaces a failed fetch as an ApiError and does NOT cache the failure (retry re-fetches)', async () => {
    let fail = true
    const { calls } = stubFetch(() =>
      fail
        ? { status: 500, body: { error: { type: 'internal_error', detail: 'boom' } } }
        : { status: 200, body: cloneRuleFieldsFixture() },
    )

    const err = await getRuleFieldsCatalog().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).type).toBe('internal_error')
    expect(calls).toHaveLength(1)

    // A second consumer on the settled failure also saw the error, not a cache.
    fail = false
    const retry: RuleFieldsCatalog = await getRuleFieldsCatalog()
    expect(calls).toHaveLength(2)
    expect(retry).toEqual(ruleFieldsFixture)
  })

  it('resetRuleFieldsCatalog() forces a refetch', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: cloneRuleFieldsFixture() }))
    const first = await getRuleFieldsCatalog()
    await getRuleFieldsCatalog()
    expect(calls).toHaveLength(1)

    resetRuleFieldsCatalog()
    const second = await getRuleFieldsCatalog()
    expect(calls).toHaveLength(2)
    expect(second).not.toBe(first)
    expect(second).toEqual(first)
  })
})
