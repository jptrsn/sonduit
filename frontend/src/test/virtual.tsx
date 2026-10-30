// Shared jsdom helpers for @tanstack/react-virtual v3 tests.
//
// jsdom has no layout: no ResizeObserver, `getBoundingClientRect` returns
// zeros and `clientHeight`/`scrollHeight` are 0. v3 measures the scroll
// viewport from `clientWidth`/`clientHeight` (via the rect observer) and
// re-reads the rect on every ResizeObserver callback, so tests must stub
// both to make a window of rows visible.
import { act } from '@testing-library/react'

export const DEFAULT_VIEWPORT_HEIGHT = 480

interface StubObserver {
  fire(): void
}

const liveObservers = new Set<StubObserver>()

if (typeof globalThis.ResizeObserver === 'undefined') {
  class ResizeObserverStub implements StubObserver {
    private readonly callback: ResizeObserverCallback

    constructor(callback: ResizeObserverCallback) {
      this.callback = callback
      liveObservers.add(this)
    }

    fire(): void {
      this.callback([], this as unknown as ResizeObserver)
    }

    observe(): void {}

    unobserve(): void {}

    disconnect(): void {
      liveObservers.delete(this)
    }
  }
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver
}

/** Re-run every live (stubbed) ResizeObserver so rect changes take effect. */
export function fireResize(): void {
  act(() => {
    for (const observer of liveObservers) {
      observer.fire()
    }
  })
}

/**
 * Make `element` report a fixed viewport: `height` for the virtualizer's
 * scroll rect, `scrollHeight` for the scrolled element's full extent. Call
 * before the first render whose rows should materialise, or call
 * `fireResize()` afterwards.
 */
export function stubViewportRect(element: HTMLElement, height: number, scrollHeight = 0): void {
  element.getBoundingClientRect = () =>
    ({
      height,
      width: 800,
      top: 0,
      left: 0,
      right: 800,
      bottom: height,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    }) as DOMRect
  Object.defineProperty(element, 'clientHeight', { configurable: true, get: () => height })
  Object.defineProperty(element, 'clientWidth', { configurable: true, get: () => 800 })
  Object.defineProperty(element, 'scrollHeight', { configurable: true, get: () => scrollHeight })
}

/** Set `scrollTop` and dispatch the scroll event (what the offset observer reads). */
export function fireScroll(element: HTMLElement, scrollTop: number): void {
  act(() => {
    element.scrollTop = scrollTop
    element.dispatchEvent(new Event('scroll'))
  })
}
