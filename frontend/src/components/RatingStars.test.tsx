import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RatingStars } from './RatingStars'
import { stubFetch } from '../test/fetch-stub'
import type { StubResponse } from '../test/fetch-stub'

// Unit-05 step 1, criterion 1: the frozen 0–100 int ⇄ 0–5 half-star mapping
// and the PUT /tracks/{id}/rating round trip (trigger (b)).
//
// Assertion substrate (observed from the rendered MUI v7.3.11 DOM, not
// guessed): the radios are <input type="radio" value="3.5"> toggling the
// `checked` property — there is NO aria-checked or aria-valuenow anywhere in
// MUI's Rating DOM. The per-value attributes that genuinely differ are (a)
// the single checked radio's `value` (interactive) and (b) the root
// `aria-label` ("3.5 Stars" / "1 Star" / "0 Stars" via defaultLabelText) on
// the readOnly root <span role="img">. The table pins BOTH, so a wrong
// divisor (rating / 2) or a rounding drift (Math.round to whole stars)
// fails on every mismatching row.
//
// userEvent.click uses { skipHover: true }: the hover move step dispatches
// mousemove, and MUI's handleMouseMove divides by the root's rect width —
// 0 in jsdom — landing hover=NaN, which handleChange then reports as the
// new value (NaN, not the clicked 3.5). Skipping the hover step keeps the
// click path clean; the hover affordance itself is MUI's, not ours.

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// [rating (0–100 prop), stars (0–5 expected display)] — the unit spec's table.
const DISPLAY_TABLE: [number, number][] = [
  [0, 0],
  [10, 0.5],
  [20, 1],
  [40, 2],
  [70, 3.5],
  [100, 5],
]

function labelText(stars: number): string {
  return `${stars || '0'} Star${stars !== 1 ? 's' : ''}`
}

function checkedRadioValues(): string[] {
  return screen
    .getAllByRole('radio')
    .filter((radio) => (radio as HTMLInputElement).checked)
    .map((radio) => (radio as HTMLInputElement).value)
}

// Criterion 1 (vitest half): display mapping, table-driven, both render modes.
describe('RatingStars — criterion 1: 0–100 ⇄ 0–5 half-star display mapping', () => {
  it.each(DISPLAY_TABLE)(
    'rating %i renders %s stars (readOnly aria-label + checked radio value)',
    (rating, stars) => {
      stubFetch(() => ({ status: 200, body: { track_id: 7, rating } }))

      const readOnly = render(<RatingStars trackId={7} rating={rating} />)
      expect(screen.getByRole('img')).toHaveAttribute('aria-label', labelText(stars))
      expect(screen.queryAllByRole('radio')).toHaveLength(0)
      readOnly.unmount()
      cleanup()

      render(<RatingStars trackId={7} rating={rating} interactive />)
      // 0 stars checks no radio (the empty radio is checked only for null);
      // every other value checks exactly the one whose value matches.
      expect(checkedRadioValues()).toEqual(stars === 0 ? [] : [String(stars)])
    },
  )
})

describe('RatingStars — criterion 1: interactive PUT round trip', () => {
  it('changing to 3.5 issues exactly one PUT /tracks/7/rating with body {"rating":70} and keeps 3.5 on success', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: { track_id: 7, rating: 70 } }))
    render(<RatingStars trackId={7} rating={40} interactive />)

    await userEvent.click(screen.getByRole('radio', { name: '3.5 Stars' }), { skipHover: true })

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.url).toBe('/api/tracks/7/rating')
    expect(calls[0]?.init.method).toBe('PUT')
    expect(calls[0]?.init.body).toBe('{"rating":70}')
    expect((calls[0]?.init.headers as Record<string, string>)['content-type']).toBe(
      'application/json',
    )
    expect(calls).toHaveLength(1)
    // Success keeps the optimistic 3.5 (trust the response's rating 70).
    await waitFor(() => expect(checkedRadioValues()).toEqual(['3.5']))
  })

  it('clicking the already-checked 3.5 (MUI clear → onChange(null)) PUTs {"rating":0} — the frozen unrated value', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: { track_id: 7, rating: 0 } }))
    render(<RatingStars trackId={7} rating={70} interactive />)
    expect(checkedRadioValues()).toEqual(['3.5'])

    // MUI fires onChange(null) when the selected value is clicked again
    // (Rating.js handleClear, wired to the radio input's onClick); the
    // frozen mapping (invariant 28) is clear = rating 0 — the regression
    // this pins is a `stars === null` early-return (or any drop of the
    // `?? 0`), which silently stops clears from ever reaching the server.
    // handleClear ignores zero-coordinate clicks (the keyboard guard),
    // and jsdom rects are zero-sized so userEvent cannot lift clientX —
    // a real mouse click carries coordinates, fireEvent carries them
    // explicitly (clicking an already-checked radio fires click, not
    // change, which is exactly the handleClear path).
    fireEvent.click(screen.getByRole('radio', { name: '3.5 Stars' }), {
      clientX: 5,
      clientY: 5,
    })

    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.init.body).toBe('{"rating":0}')
    await waitFor(() => expect(checkedRadioValues()).toEqual([]))
  })

  it('a 404 track_not_found reverts the display to the prop and the Snackbar shows the structured detail', async () => {
    const { calls } = stubFetch(() => ({
      status: 404,
      body: { error: { type: 'track_not_found', detail: 'track 7 not found' } },
    }))
    render(<RatingStars trackId={7} rating={40} interactive />)

    await userEvent.click(screen.getByRole('radio', { name: '3.5 Stars' }), { skipHover: true })

    const snackbar = await screen.findByRole('alert')
    expect(snackbar).toHaveTextContent('track 7 not found')
    // Reverted: back to the prop's 40 → 2 stars, not the optimistic 3.5.
    await waitFor(() => expect(checkedRadioValues()).toEqual(['2']))
    expect(calls).toHaveLength(1)
    expect(calls[0]?.init.body).toBe('{"rating":70}')
  })

  it('a standard pydantic 422 (array detail) reverts and shows a generic snackbar line', async () => {
    const respond: () => StubResponse = () => ({
      status: 422,
      body: {
        detail: [
          {
            type: 'less_than_equal',
            loc: ['body', 'rating'],
            msg: 'Input should be less than or equal to 100',
            input: 110,
          },
        ],
      },
    })
    const { calls } = stubFetch(respond)
    render(<RatingStars trackId={7} rating={40} interactive />)

    await userEvent.click(screen.getByRole('radio', { name: '3.5 Stars' }), { skipHover: true })

    const snackbar = await screen.findByRole('alert')
    // ValidationErrors.detail is entry[] — no single string to surface.
    expect(snackbar).toHaveTextContent('Could not save rating')
    await waitFor(() => expect(checkedRadioValues()).toEqual(['2']))
    expect(calls).toHaveLength(1)
  })

  it('an outside rating change (refetch) re-syncs the display to the new prop', async () => {
    stubFetch(() => ({ status: 200, body: { track_id: 7, rating: 100 } }))
    const { rerender } = render(<RatingStars trackId={7} rating={40} interactive />)
    expect(checkedRadioValues()).toEqual(['2'])

    rerender(<RatingStars trackId={7} rating={100} interactive />)
    await waitFor(() => expect(checkedRadioValues()).toEqual(['5']))
  })
})

// Criterion 1 (non-interactive half): readOnly — MUI renders no radios at all,
// so no PUT is reachable.
describe('RatingStars — non-interactive is readOnly', () => {
  it('interactive=false (default) renders role=img with aria-label, zero radios, and clicking does not PUT', async () => {
    const { calls } = stubFetch(() => ({ status: 200, body: { track_id: 7, rating: 70 } }))
    render(<RatingStars trackId={7} rating={40} />)

    expect(screen.getByRole('img')).toHaveAttribute('aria-label', '2 Stars')
    expect(screen.queryAllByRole('radio')).toHaveLength(0)

    fireEvent.click(screen.getByRole('img'))
    fireEvent.click(screen.getByRole('img'))
    expect(calls).toHaveLength(0)
  })
})
