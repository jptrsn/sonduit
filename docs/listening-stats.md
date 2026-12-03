# Listening stats: `/api/stats`, `/api/tracks?sort=affinity`, `/api/library/surprise`, `/api/whoami`

Operator/consumer documentation for the multi-user listening surface implemented by the
multi-user-ui-stats intent (units 01–06). Implementation lives in `backend/app/db/history.py`
(the ONE affinity implementation), `backend/app/api/stats.py`, `backend/app/api/tracks.py`,
`backend/app/api/surprise.py` and `backend/app/api/whoami.py`; the frozen semantics are the
unit specs under `.ai-dlc/multi-user-ui-stats/`.

Every request/response sample below was emitted by the real routes over `MockMA`/`MockHA` on
the corpus described in [The corpus behind the samples](#the-corpus-behind-the-samples), and is
byte-pinned by `backend/tests/test_stats_docs.py` — if a sample and the code disagree, the
tests are the arbiter and this page is the bug.

## What this is

Five read-only surfaces over one table (`playback_history`) and the catalog:

| Surface | What it answers |
| --- | --- |
| `GET /api/stats/summary?days=` | counts + the three top-lists over a window |
| `GET /api/stats/history?limit=` | the most-recent-first event feed |
| `GET /api/stats/affinity?limit=` | D4's affinity score, per track, with its components |
| `GET /api/tracks?sort=affinity` | the catalog **in affinity order** (same rows, same envelope) |
| `GET /api/library/surprise?limit=&seed=` | D5's weighted draw — a "Surprise me" list |
| `GET /api/whoami` | who the proxy says this request is |

None of them writes anything and none of them calls Music Assistant (NFR-1, invariant 2): a
stats page that changed `play_count` would make itself true. Each is reachable **bare**
(`http://<host>:8099/api/...`) and through the HA Ingress prefix
(`.../api/sonduit/api/...`) with byte-identical answers (invariants 10/14).

Identity is `X-Remote-User-Id`, injected by the Home Assistant supervisor proxy — **never**
supplied by the SPA and never read from a query parameter (invariants 7/25). A missing or
blank header resolves to the default user, so a single-user install works with no
configuration at all.

## The corpus behind the samples

Three lazily-indexed tracks, one viewer (`default`), on a clock frozen at
`2026-12-02T12:00:00.000000Z`:

| track | title | artist / album | added | own plays | own skips | own rating |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Midnight City | M83 / Hurry Up, We're Dreaming | 30 d | 4 | 0 | — |
| 2 | Get Lucky | Daft Punk / Random Access Memories | 7 d | 1 | 2 | 80 |
| 3 | No Metadata | — | 2 d | 0 | 0 | — |

Plus two `user_id = NULL` plays on track 2 (the honest-NULL arm — see
[The attribution reality](#the-attribution-reality)). Because those rows belong to nobody, the
catalog projections below read `play_count: 0` even on the track they were played on.

Two more viewers appear in the samples: `01kd3n8r…` (Marlene), who played **all three** tracks
today, and `nobody`, who has no rows of their own at all. Marlene's draw is therefore empty —
everything is inside the 7-day exclusion window — and `nobody`'s is a pure cold-start ranking.

## `GET /api/whoami` — who am I talking as?

The identity the proxy gave *this* request, read server-side from intent-4 D7's header family.
The SPA's header chip is its only consumer today, and it is the reason the invariant-25 rule
needs stating twice: the response **displays** an identity, so the request must never carry one.

Absent headers (a single-user install, or a direct port-8099 request):

```http
GET /api/whoami HTTP/1.1

→ 200
{
  "user_id": "default",
  "display_name": null,
  "is_default": true
}
```

A supervised panel sends the id:

```http
GET /api/whoami HTTP/1.1
X-Remote-User-Id: 01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13

→ 200
{
  "user_id": "01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13",
  "display_name": null,
  "is_default": false
}
```

…and the display name with it:

```http
GET /api/whoami HTTP/1.1
X-Remote-User-Id: 01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13
X-Remote-User-Display-Name: Marlene

→ 200
{
  "user_id": "01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13",
  "display_name": "Marlene",
  "is_default": false
}
```

Three rules worth knowing:

* `display_name` is the sibling header **verbatim, or `null`**. sonduit has no user directory;
  it never invents a name and never echoes the id back as one (a blank header is the same as
  an absent one). The chip falls back to `user_id`, then to "Sonduit" when `is_default`.
* `is_default` is exactly `user_id == DEFAULT_USER_ID` — not "the header was missing". A
  header that literally says `default` gets the single-user arm too.
* A `?user_id=` parameter changes nothing. Identity has one source (invariant 7); a
  URL-selectable identity would make the chip a link that claims to be someone else.

## `GET /api/stats/summary?days=` — the window

`days` is clamped into 1–365 (and `limit` into 1–50) rather than refused; `window_days` echoes
the window the counts **actually used**, so the response — not the argument — is the truth.

```http
GET /api/stats/summary?days=30 HTTP/1.1

→ 200
{
  "window_days": 30,
  "plays": 5,
  "skips": 2,
  "top_artists": [
    {
      "name": "M83",
      "plays": 4
    },
    {
      "name": "Daft Punk",
      "plays": 1
    }
  ],
  "top_albums": [
    {
      "album": "Hurry Up, We're Dreaming",
      "artist": "M83",
      "plays": 4
    },
    {
      "album": "Random Access Memories",
      "artist": "Daft Punk",
      "plays": 1
    }
  ],
  "top_tracks": [
    {
      "track_id": 1,
      "title": "Midnight City",
      "artist": "M83",
      "album": "Hurry Up, We're Dreaming",
      "plays": 4
    },
    {
      "track_id": 2,
      "title": "Get Lucky",
      "artist": "Daft Punk",
      "album": "Random Access Memories",
      "plays": 1
    }
  ]
}
```

Counts are `kind = 'play'` / `kind = 'skip'` rows for the requesting user inside the window.
Top-lists are `COUNT(*) DESC` with a name tie-break; `top_albums` groups on `(album, artist)`,
so two artists sharing an album title get two rows.

## `GET /api/stats/history?limit=` — the feed

A **bare array** (the U3 list-route convention), most-recent-first (`occurred_at DESC`,
`id DESC`), with the track projection. No `artwork_url`: the shipped projection carries none.

```http
GET /api/stats/history?limit=5 HTTP/1.1

→ 200
[
  {
    "track_id": 1,
    "title": "Midnight City",
    "artist": "M83",
    "album": "Hurry Up, We're Dreaming",
    "kind": "play",
    "source": "telemetry",
    "occurred_at": "2026-12-01T12:00:00.000000Z"
  },
  {
    "track_id": 1,
    "title": "Midnight City",
    "artist": "M83",
    "album": "Hurry Up, We're Dreaming",
    "kind": "play",
    "source": "telemetry",
    "occurred_at": "2026-12-01T12:00:00.000000Z"
  },
  {
    "track_id": 2,
    "title": "Get Lucky",
    "artist": "Daft Punk",
    "album": "Random Access Memories",
    "kind": "play",
    "source": "telemetry",
    "occurred_at": "2026-11-30T12:00:00.000000Z"
  },
  {
    "track_id": 1,
    "title": "Midnight City",
    "artist": "M83",
    "album": "Hurry Up, We're Dreaming",
    "kind": "play",
    "source": "telemetry",
    "occurred_at": "2026-11-30T12:00:00.000000Z"
  },
  {
    "track_id": 2,
    "title": "Get Lucky",
    "artist": "Daft Punk",
    "album": "Random Access Memories",
    "kind": "skip",
    "source": "telemetry",
    "occurred_at": "2026-11-29T12:00:00.000000Z"
  }
]
```

Two rows share an `occurred_at` above and keep their batch order — the two identical plays
landed in the same second and the tie-break is `id DESC`. `source` is which of the three
writers recorded the row (`telemetry`, `subsonic`, `sync`).

## `GET /api/stats/affinity?limit=` — the score

```http
GET /api/stats/affinity?limit=10 HTTP/1.1

→ 200
[
  {
    "track_id": 2,
    "title": "Get Lucky",
    "artist": "Daft Punk",
    "album": "Random Access Memories",
    "score": 0.618517192275563,
    "components": {
      "rating": 0.8,
      "play": 0.43067655807339306,
      "recency": 0.9355069850316178,
      "recency_added": 0.8898817709880238,
      "skip_ratio": 1.0
    }
  },
  {
    "track_id": 1,
    "title": "Midnight City",
    "artist": "M83",
    "album": "Hurry Up, We're Dreaming",
    "score": 0.5057354810435641,
    "components": {
      "rating": 0.0,
      "play": 1.0,
      "recency": 0.9672161004820059,
      "recency_added": 0.6065306597126334,
      "skip_ratio": 0.0
    }
  },
  {
    "track_id": 3,
    "title": "No Metadata",
    "artist": null,
    "album": null,
    "score": 0.0967216100482006,
    "components": {
      "rating": 0.0,
      "play": 0.0,
      "recency": 0.0,
      "recency_added": 0.9672161004820059,
      "skip_ratio": 0.0
    }
  }
]
```

`score` is a **weighted sum, not a percentage** — it can be negative (a track you skip without
ever playing it) and it is not comparable between users: the `play` term is normalized against
*your own* most-played track, so the same listening habits produce different scores in two
households. `components` are the five terms before weighting, so a surprising score is
diagnosable rather than mysterious.

Track 2 outscores track 1 with one play to track 1's four: the rating term (0.8 of a possible
0.45) plus a recent skip-free-ish profile beats raw volume. That is intent D4 as ratified.

## The constants table — tune here

One place holds D4's numbers: `AFFINITY_W`, `AFFINITY_WINDOW_DAYS`, `AFFINITY_RECENT_DECAY_DAYS`
and `AFFINITY_ADDED_DECAY_DAYS` in `backend/app/db/history.py`. `backend/tests/test_stats_api.py`
pins them verbatim, so retuning is a deliberate two-file edit rather than a silent drift.

Written as Python literals in `app/db/history.py` (the ratified table writes the
tenths as `0.30`/`0.10`; these are the same numbers as the source spells them):

| Constant | Value | What it does |
| --- | --- | --- |
| `AFFINITY_W["rating"]` | `0.45` | weight on `rating / 100` (the requester's own rating) |
| `AFFINITY_W["play"]` | `0.3` | weight on log-scaled play count, normalized to the user's max |
| `AFFINITY_W["recency"]` | `0.15` | weight on `exp(-age_days(last_play) / 30)` |
| `AFFINITY_W["recency_added"]` | `0.1` | weight on `exp(-age_days(date_added) / 60)` — the cold-start term |
| `AFFINITY_W["skip"]` | `0.1` | weight on `skips / (1 + plays)`, **subtracted** |
| `AFFINITY_WINDOW_DAYS` | `90` | events older than this are not counted at all |
| `AFFINITY_RECENT_DECAY_DAYS` | `30` | half-life-ish scale for the last-play decay |
| `AFFINITY_ADDED_DECAY_DAYS` | `60` | decay scale for the added-recency term |
| `SURPRISE_MIN_WEIGHT` | `0.05` | the sampling floor (not a D4 weight) in `backend/app/api/surprise.py` |

Two things the table does *not* need, because the design says so: `tracks.rating` is dead
(invariant 16 — `user_ratings` is the only rating source), and there is no per-user weight
override — one tuning table for the whole install keeps the meaning of "your affinity" stable
across devices.

## `GET /api/tracks?sort=affinity` — the catalog in affinity order

`sort` is optional and takes exactly `date_added` (the repository's frozen order, the default)
or `affinity`; anything else is FastAPI's `422`, never a silent fall-back — a client that
mistyped the value must not be shown the catalog order and believe it is affinity.

Omitting `sort` (or naming `date_added`) answers `date_added DESC, id DESC` exactly as before
this option existed:

```http
GET /api/tracks?limit=10 HTTP/1.1

→ 200
{
  "items": [
    {
      "id": 3,
      "provider": "local--1",
      "provider_item_id": "f-3",
      "title": "No Metadata",
      "artist": null,
      "album": null,
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-30T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    },
    {
      "id": 2,
      "provider": "local--1",
      "provider_item_id": "f-2",
      "title": "Get Lucky",
      "artist": "Daft Punk",
      "album": "Random Access Memories",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 80,
      "date_added": "2026-11-25T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    },
    {
      "id": 1,
      "provider": "local--1",
      "provider_item_id": "f-1",
      "title": "Midnight City",
      "artist": "M83",
      "album": "Hurry Up, We're Dreaming",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-02T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    }
  ],
  "total": 3
}
```

`sort=affinity` re-orders those same rows; the envelope, the row shape and `total` are
unchanged, so a paged client cannot tell the two arms apart from the metadata:

```http
GET /api/tracks?limit=10&sort=affinity HTTP/1.1

→ 200
{
  "items": [
    {
      "id": 2,
      "provider": "local--1",
      "provider_item_id": "f-2",
      "title": "Get Lucky",
      "artist": "Daft Punk",
      "album": "Random Access Memories",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 80,
      "date_added": "2026-11-25T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    },
    {
      "id": 1,
      "provider": "local--1",
      "provider_item_id": "f-1",
      "title": "Midnight City",
      "artist": "M83",
      "album": "Hurry Up, We're Dreaming",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-02T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    },
    {
      "id": 3,
      "provider": "local--1",
      "provider_item_id": "f-3",
      "title": "No Metadata",
      "artist": null,
      "album": null,
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-30T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null
    }
  ],
  "total": 3
}
```

Same three rows as `GET /api/stats/affinity` above, in the same order (track 2, then 1, then 3)
— deliberately: the affinity arm reads its order from `app/db/history.py`'s single
implementation rather than restating the formula, so the Library's sort control and the stats
endpoint cannot drift (invariants 29/37/38). `q=` composes with either sort, and an `offset`
page is a slice of the one total order.

The rows carry no `score`: the score belongs to the affinity endpoint. The Library table shows
the catalog columns it has always shown.

## `GET /api/library/surprise` — the draw

Weighted **without replacement** over the requester's own catalog rows, in proportion to
`max(affinity, SURPRISE_MIN_WEIGHT)` (D5). It writes nothing — *a surprise is not a play*:
no history row, no `play_count`, no queue, no MA call.

```http
GET /api/library/surprise?limit=10&seed=13 HTTP/1.1

→ 200
{
  "items": [
    {
      "id": 3,
      "provider": "local--1",
      "provider_item_id": "f-3",
      "title": "No Metadata",
      "artist": null,
      "album": null,
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-30T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null,
      "score": 0.0967216100482006
    }
  ],
  "seed": 13
}
```

`limit` is clamped into 1–50; each item is a `TrackOut` row plus the **raw** affinity it was
drawn with (`score` is never the floored weight, so a floored candidate is visible).

Four semantics that explain most "why didn't I see X" questions:

* **7-day exclusion.** A track the requester `play`ed inside the last 7 days is not a
  candidate — a surprise that repeats last night's queue is not a surprise. A `skip` inside
  that window does **not** exclude it: refusing a track once is not the same as never wanting
  it again.
* **The weight floor.** `SURPRISE_MIN_WEIGHT = 0.05` floors the sampling weight, so a track
  with a *negative* affinity (you skip it every time) is not drawn, while a never-played track
  still has a real chance of appearing. The floor is the weight only — the `score` in the
  response stays raw.
* **`seed` for automation and testing.** A seed is echoed back verbatim, and the same seed
  twice is the same list twice, byte for byte — which turns "send me the seed" into a
  reproducible bug report and lets a test (and the e2e journey) pin one draw.

* **The `?seed=` passthrough in the UI.** The Library toolbar's Surprise-me button forwards a
  `seed` it finds in the URL (`#/library?seed=42`, or the document query the same name), so an
  automated run can pin a draw without a dev-only control. A value that is not an integer is
  ignored and the draw is the server's own — a stale bookmark must not break the toolbar.

A **seed-less** request draws from the server's own entropy and echoes `"seed": null` — that
arm is deliberately not replayable. It is also the honest-empty arm: a viewer who played
everything in the catalog within the last 7 days has no candidates, and the answer is an empty
list rather than a padded one or an error.

```http
GET /api/library/surprise?limit=10 HTTP/1.1
X-Remote-User-Id: 01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13

→ 200
{
  "items": [],
  "seed": null
}
```

And a viewer with **no listening of their own** shows the cold-start shape: with no history,
each track's score is the recency-added term alone, all three weights sit above the floor, and
the whole catalog (three rows) is smaller than `limit` — so all three are drawn.

```http
GET /api/library/surprise?limit=10&seed=7 HTTP/1.1
X-Remote-User-Id: nobody

→ 200
{
  "items": [
    {
      "id": 1,
      "provider": "local--1",
      "provider_item_id": "f-1",
      "title": "Midnight City",
      "artist": "M83",
      "album": "Hurry Up, We're Dreaming",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-02T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null,
      "score": 0.06065306597126335
    },
    {
      "id": 3,
      "provider": "local--1",
      "provider_item_id": "f-3",
      "title": "No Metadata",
      "artist": null,
      "album": null,
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-30T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null,
      "score": 0.0967216100482006
    },
    {
      "id": 2,
      "provider": "local--1",
      "provider_item_id": "f-2",
      "title": "Get Lucky",
      "artist": "Daft Punk",
      "album": "Random Access Memories",
      "duration": null,
      "artwork_url": null,
      "play_count": 0,
      "skip_count": 0,
      "rating": 0,
      "date_added": "2026-11-25T12:00:00.000000Z",
      "last_played": null,
      "last_skipped": null,
      "score": 0.08898817709880238
    }
  ],
  "seed": 7
}
```


## The attribution reality

History rows carry the user from **whichever writer recorded them**, and one of those writers
has no user to record. This is the single most common source of "the numbers look wrong", so
state it plainly (intent fact 2, invariant 36):

* **The acting user wins.** A play or skip observed over the Home Assistant WebSocket carries
  the `context.user_id` of whoever started it — a voice-assistant command lands under the
  person who spoke, and their stats are theirs.
* **Originless changes land nowhere.** A change with no `context.user_id` — an **automation**,
  a script, a node-red flow, anything the cat's own schedule started — writes `user_id = NULL`.
  Those rows are counted by **nobody**: they do not fold into `default`, they do not appear in
  any user's summary, history, affinity, sort or draw. Folding them into the default user was
  rejected precisely because it would quietly attribute the household's automation listening to
  whoever installed the add-on.
* **Restarts never inflate counts.** A Home Assistant restart, an add-on restart, or sonduit
  reconnecting re-announces the current player state. Those seed/bootstrap transitions move
  the live telemetry counters as before and write **zero** history rows: a re-announce is not a
  play. If your numbers jumped after every restart, that is the bug — not the expectation.
* **Subsonic and sync land on the credential row.** A scrobble from a Subsonic client writes
  the row of the user whose credentials authenticated it; the offline-sync batch does the same.
  Identity there is the credential row (invariant 33), never a header.

Practical consequence: when a household's stats look empty for a person you expected to see,
check whether the plays came from an automation. There is no per-automation attribution to
add — the honest answer is that those plays have no user, and `config/auth/list` is never
consulted (sonduit does not enumerate HA users; the proxy tells it who asked).

## NOT-VERIFIED checklist

What this page and this suite **cannot** claim, because the harness has no real Home Assistant:

- [ ] Voice-assistant play lands under the *acting* user on a real HA install. The unit tests
      pin the code path from a state dict's `context.user_id` to the row; the wiring that
      populates that field is HA's, and only a real panel with two users can observe it.
- [ ] Automation-origin play lands under **nobody** on a real install (the NULL arm above).
      Simulated in `backend/tests/test_pipeline.py` with a crafted context, not observed.
- [ ] `X-Remote-User-Display-Name` is what a real supervisor actually sends, and for which
      request classes. The route reads the header verbatim; the header's presence in a real
      proxied panel is unverified, and the chip's name arm may never render.
- [ ] The per-user isolation of these endpoints under a multi-user HA group setup
      (`config/auth/list` untouched — sonduit never reads the user registry).
- [ ] Real-HA restart behaviour (no count inflation) end to end. The seed pin is unit-level.
- [ ] Anything inside the container: this unit changed no `config.yaml`, no Dockerfile and no
      add-on packaging, so the container checks are **N/A — recorded as such**, not passed.

## Testing map

| Claim | Pinned by |
| --- | --- |
| The samples on this page | `backend/tests/test_stats_docs.py` |
| The affinity formula and constants | `backend/tests/test_stats_api.py` (the ONE implementation) |
| `sort=affinity` equals the stats order; default byte-identical | `backend/tests/test_tracks_sort_affinity.py` |
| The three whoami header arms, header-only identity | `backend/tests/test_whoami_api.py` |
| The draw's weights, exclusion window, seed determinism | `backend/tests/test_surprise.py` |
| The chip's arms, the draw UI, the sort control | `frontend/src/components/WhoamiChip.test.tsx`, `frontend/src/views/LibraryView.test.tsx`, `frontend/src/App.test.tsx` |
| No identity header on any call (invariant 25) | `frontend/src/lib/api.test.ts` |
| The journey on the real stack, both Ingress shapes | `frontend/e2e/stats-journey.spec.ts`, `frontend/e2e/stats.spec.ts` |
