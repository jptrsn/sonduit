// playbackSession (unit 05, step 2): the module singleton's contract —
// set/get, subscriber notification, unsubscribe stopping delivery, and
// __resetForTests clearing BOTH the id and the subscribers. This is the
// ONE sanctioned picker→bar coupling (invariant 28: NOT a sonduit event).

import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  __resetForTests,
  getPlayerId,
  setPlayerId,
  subscribePlayerId,
} from './playbackSession'

afterEach(() => {
  __resetForTests()
})

describe('playbackSession — set/get', () => {
  it('starts empty and stores the last set id', () => {
    expect(getPlayerId()).toBeNull()
    setPlayerId('kitchen-speaker')
    expect(getPlayerId()).toBe('kitchen-speaker')
    setPlayerId('bedroom-speaker')
    expect(getPlayerId()).toBe('bedroom-speaker')
  })
})

describe('playbackSession — subscribers', () => {
  it('a subscriber is notified with the stored id on every set', () => {
    const seen: Array<string | null> = []
    subscribePlayerId((id) => seen.push(id))
    setPlayerId('kitchen-speaker')
    setPlayerId('bedroom-speaker')
    expect(seen).toEqual(['kitchen-speaker', 'bedroom-speaker'])
    expect(getPlayerId()).toBe('bedroom-speaker')
  })

  it('the returned unsubscribe stops delivery (and is idempotent)', () => {
    const listener = vi.fn()
    const unsubscribe = subscribePlayerId(listener)
    setPlayerId('kitchen-speaker')
    expect(listener).toHaveBeenCalledTimes(1)
    unsubscribe()
    unsubscribe()
    setPlayerId('bedroom-speaker')
    expect(listener).toHaveBeenCalledTimes(1)
    expect(listener).toHaveBeenCalledWith('kitchen-speaker')
  })

  it('multiple subscribers each get the id; one unsubscribing spares the others', () => {
    const a = vi.fn()
    const b = vi.fn()
    const unsubA = subscribePlayerId(a)
    subscribePlayerId(b)
    setPlayerId('kitchen-speaker')
    unsubA()
    setPlayerId('bedroom-speaker')
    expect(a).toHaveBeenCalledTimes(1)
    expect(b).toHaveBeenCalledTimes(2)
  })
})

describe('playbackSession — __resetForTests', () => {
  it('clears the id AND the subscribers (no leak between tests)', () => {
    const listener = vi.fn()
    subscribePlayerId(listener)
    setPlayerId('kitchen-speaker')
    __resetForTests()
    expect(getPlayerId()).toBeNull()
    setPlayerId('bedroom-speaker')
    expect(listener).toHaveBeenCalledTimes(1) // only the pre-reset call
  })
})
