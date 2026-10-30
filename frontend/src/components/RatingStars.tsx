import { useEffect, useState } from 'react'
import { Alert, Rating, Snackbar } from '@mui/material'
import { ApiError, apiFetch } from '../lib/api'

// Mirror of app/api/tracks.py RatingOut (PUT /tracks/{id}/rating 200 body).
interface RatingOut {
  track_id: number
  rating: number
}

export interface RatingStarsProps {
  trackId: number
  rating: number
  interactive?: boolean
}

// A standard pydantic 422 (ValidationErrors) carries detail[] entries, not
// one human string — there is no structured `detail` to surface, so the
// failure line is generic (the msg entries are validator jargon).
const GENERIC_FAILURE = 'Could not save rating'

// FR-1.3 (D4, trigger (b)): the frozen 0–100 int ⇄ 0–5 half-star mapping —
// display value = rating / 20, writes round back with Math.round(stars * 20)
// (0↔0, 10↔0.5, …, 100↔5). Interactive rows PUT optimistically; a failed
// PUT reverts the display to the prop (the last good value) and surfaces the
// structured error's `detail` in a Snackbar. Unrated rows show 0 (the API's
// COALESCE). Non-interactive renders the Rating readOnly (no radios, no PUT).
export function RatingStars({ trackId, rating, interactive = false }: RatingStarsProps) {
  const [display, setDisplay] = useState<number>(rating / 20)
  const [snackbar, setSnackbar] = useState<string | null>(null)

  // An outside change of the prop (row refetch) re-syncs the local display.
  useEffect(() => {
    setDisplay(rating / 20)
  }, [rating])

  async function save(stars: number | null): Promise<void> {
    if (!interactive) {
      return
    }
    const optimistic = stars ?? 0
    setDisplay(optimistic)
    try {
      const saved = await apiFetch<RatingOut>(`/tracks/${trackId}/rating`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ rating: Math.round(optimistic * 20) }),
      })
      // Success keeps the local value — trusting the response's rating.
      setDisplay(typeof saved?.rating === 'number' ? saved.rating / 20 : optimistic)
    } catch (err) {
      // Revert to the prop: the last value the server is known to hold.
      setDisplay(rating / 20)
      setSnackbar(err instanceof ApiError && err.detail !== '' ? err.detail : GENERIC_FAILURE)
    }
  }

  return (
    <>
      <Rating
        size="small"
        max={5}
        precision={0.5}
        value={display}
        readOnly={!interactive}
        onChange={(_event, stars) => {
          void save(stars)
        }}
      />
      <Snackbar open={snackbar !== null} autoHideDuration={5000} onClose={() => setSnackbar(null)}>
        <Alert severity="error" onClose={() => setSnackbar(null)}>
          {snackbar ?? ''}
        </Alert>
      </Snackbar>
    </>
  )
}

export default RatingStars
