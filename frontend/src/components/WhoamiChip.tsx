import { useEffect, useState } from 'react'
import { Chip } from '@mui/material'
import { getWhoami } from '../lib/api'
import type { Whoami } from '../lib/types'

// The label rule the frozen contract states, as one function so the vitest arms
// and the reader see the same thing: the proxy's display name when it sent one;
// otherwise the HA user id; and for a single-user install (``is_default``) the
// id is the literal string "default", which is not a name a person would want in
// their header — "Sonduit" is.
//
// The ``typeof`` guards are the shape check, not decoration: a response that is
// not the three-field object (an array, a proxied error page's JSON, a future
// projection without ``user_id``) has nothing honest to display, so it yields
// ``null`` and the chip stays absent. Rendering a chip with no label — or with
// ``undefined`` in it — would be the fabricated identity this component exists
// to prevent.
export function whoamiLabel(whoami: Whoami): string | null {
  if (typeof whoami.user_id !== 'string' || whoami.user_id === '') {
    return null
  }
  if (typeof whoami.display_name === 'string' && whoami.display_name !== '') {
    return whoami.display_name
  }
  if (whoami.is_default === true) {
    return 'Sonduit'
  }
  return whoami.user_id
}

// Intent 9 D6/U6's header chip: who the proxy says you are, read from
// GET /api/whoami.
//
// ONE read per load (the frozen contract) — the chip is a mount-time fact, not a
// poll target: identity is the supervisor's per-request header, so it cannot
// change without a document load, and a poll would add an NFR-1 cost for nothing.
// It is also not a refresh source: nothing listens to it and it publishes no
// CustomEvent (invariant 28's two events stay the only cross-component channel).
//
// A failure leaves the chip absent rather than wrong. That is deliberate: the
// alternative — "Sonduit" — is the single-user label, so a fabricated fallback
// would tell a multi-user household they are the default user, which is exactly
// the misattribution invariant 36's honest NULL refuses. The rest of the app is
// unaffected: identity is the proxy's, and no behaviour here depends on knowing it.
export function WhoamiChip() {
  const [label, setLabel] = useState<string | null>(null)
  const [userId, setUserId] = useState<string>('')

  useEffect(() => {
    let cancelled = false
    getWhoami()
      .then((next) => {
        if (cancelled) {
          return
        }
        const text = whoamiLabel(next)
        if (text === null) {
          // A malformed body is the same arm as a failure: absent, not wrong.
          setLabel(null)
          setUserId('')
          return
        }
        setLabel(text)
        setUserId(next.user_id)
      })
      .catch(() => {
        // Absent, not wrong — see the component note.
        if (!cancelled) {
          setLabel(null)
          setUserId('')
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  if (label === null) {
    return null
  }
  return (
    <Chip
      size="small"
      color="default"
      variant="outlined"
      label={label}
      title={`Signed in as ${userId}`}
      data-testid="whoami-chip"
    />
  )
}

export default WhoamiChip
