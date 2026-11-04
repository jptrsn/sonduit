---
status: completed
workflow: default
depends_on: [unit-01-rest-envelope-auth]
discipline: backend
---

# Unit 02: Subsonic Catalog — Query-Time Album/Artist Model (both families)

Intent D4/D5 + facts 1/6/8 are normative. Read-only surfaces over `tracks`
(invariants 2/4): the backlog's "read-only over the existing repos"
constraint. Zero MA calls (NFR-1), asserted. Builds against U1's frozen
envelope/auth (quote U1's spec shapes verbatim in the brief).

## Frozen contract

- **ids** (`app/subsonic/ids.py`, deterministic — same rows ⇒ same ids):
  song `tr-<tracks.id>`; album `al-mb-<mb_album_id>` when any member row
  carries `mb_album_id` (first non-null wins), else
  `al-<sha1(f"{normalize(album)}|{normalize(first_seen_artist)}").hexdigest()[:16]>`;
  artist `ar-mb-<mb_artist_id>` when any album row carries `mb_artist_id`,
  else `ar-<sha1(f"{normalize(first_seen_artist)}").hexdigest()[:16]>`.
  `normalize(s)` = `re.sub(r"\s+", " ", s.strip()).casefold()` (documented
  alongside the intent-1 dedup family; albums/artists collapse by MB id
  first, never merged in storage — invariant 4). `coverArt` ids:
  `ca-tr-<id>`, `ca-al-<album-suffix>`, `ca-ar-<artist-suffix>`; `first_seen`
  = lowest `tracks.id` among the group.
- `parse_song_id` → int; malformed/foreign-shape → `SubsonicError(70)`.
- **Music folder**: `getMusicFolders` → `{"musicFolders":{"musicFolder":
  [{"id":1,"name":"Sonduit"}]}}`; any `musicFolderId` param accepted,
  ignored.
- **Child payload** (fact 6 required `{id,isDir,title}`):
  `{id, parent:<album id>, isDir:false, title, album, artist,
  coverArt:"ca-tr-<id>" | absent, duration?, playCount, created:date_added,
  albumId, artistId, type:"music", mediaType:"song", musicBrainzId?
  (mb_track_id), userRating?(1–5, only when rating non-zero), starred?
  (starred_at), played?(last_played)}` — columns that don't exist (track,
  year, genre, size, suffix, bitRate, discNumber) are **absent**, never
  fabricated (D5).
- **AlbumID3** (required `{id,name,songCount,duration,created}`):
  `{id, name(album), artist(first_seen artist), artistId, songCount,
  duration(Σ COALESCE(duration,0)), created(MIN(date_added)), playCount?
  (Σ play_count), coverArt:"ca-al-…" | absent, userRating?(per-user avg
  over rated members — omitted when none rated), musicBrainzId?
  (mb_album_id), played?(MAX(last_played))}`.
- **ArtistID3** (required `{id,name}`): `{id, name, albumCount, coverArt?
  (first album's), starred?(starred_at — U3 populates, absent meanwhile),
  musicBrainzId?(mb_artist_id)}`.
- **ID3 family**: `getArtists` → `{"artists":{"ignoredArticles":"The An A
   A ","index":[{"name":<first letter uppercase, non-alpha → "#">,"artist":
  [ArtistID3…]}]}}` ordered by (name, id); `getArtist(id)` →
  `{"artist":{ArtistID3 + "album":[AlbumID3…]}}`; `getAlbum(id)` →
  `{"album":{AlbumID3 + "song":[Child… (position: none — ordered by
  tracks.id)]}}`; `getSong(id)` → `{"song":Child}`; unknown ids → 70.
- **Legacy family** (thin aliases over the same rows): `getIndexes` →
  `{"indexes":{"lastUpdated":<max date_added epoch-ms>,"ignoredArticles":…,
  "index":[{name, "artist":[{"id":<album id>,"name":<album>,"coverArt"?
  ,artistId?…}]}]}}` (albums keyed by first-letter of their
  album-artist, matching `getIndexes`' file-tree spirit: artists→albums);
  `getMusicDirectory(id)`: album id → `{"directory":{"id", "name":<album>,
  "parent":<artist id>, "child":[Child…]}}`; artist id → children = its
  albums as directory entries (`isDir:true, albumCount`); unknown → 70.
- **Lists**: `getAlbumList2` → `{"albumList2":{"album":[AlbumID3…]}}`;
  `getAlbumList` → `{"albumList":{"album":[Child-shaped album entries
  (isDir:true, title=album, album absent, path absent)]}}`; types (fact 8):
  `alphabeticalByName` (name, id), `alphabeticalByArtist`
  (artist, name, id), `newest` (created DESC, id DESC), `frequent`
  (Σ play_count DESC, id), `highest` (per-user avg userRating DESC over
  rated members, id), `random` (`ORDER BY RANDOM()` — deterministic seed
  per test via `sqlite3 PRAGMA function_seq`-free observation: assert
  membership + count, not order); `size` default 10 clamp [1, 500],
  `offset` ≥ 0; `starred`/`recent`/`byYear`/`byGenre` → error 0 (D5);
  unknown `type` → error 0.
- `getGenres` → `{"genres":{"genre":[]}}`; `getSongsByGenre(genre,count?,
  offset?)` → `{"songsByGenre":{"song":[]}}`; `getRandomSongs(size?,
  genre?|fromYear?|toYear?)` → genre/year supplied → error 0, else
  `{"randomSongs":{"song":[Child…]}}` (`ORDER BY RANDOM()`, size default
  10 clamp [1,500]).
- Owner-joined state (per the credential's `user_id`, invariant 6):
  `userRating = round(rating/20)` (1–5) when `rating > 0`; `starred` from
  `user_ratings.starred_at` (column lands in U3 — read
  `COALESCE`-guarded so U2 passes pre-U5 schema? **No**: U2 depends on U1
  only; `starred`/`starred_at` is U3's. U2 omits `starred` entirely; U3
  adds it and its test extends the payload).

## Scope

- `backend/app/subsonic/ids.py`, `catalog.py`, `catalog_api.py`
  (route module; every handler `authenticate()`s first; include line in
  `router.py` before the catch-all)
- Tests: `backend/tests/test_subsonic_ids.py`,
  `test_subsonic_catalog.py` (seeds via `app.state.db` +
  `get_or_insert_track`, two providers sharing mb ids to pin the collapse)

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — ids + views** (`ids.py`, `catalog.py`,
  `test_subsonic_ids.py`): determinism, MB-preferred collapse, normalize
  edges (whitespace/case), first_seen rule.
- **Step 2 — ID3 routes** (`catalog_api.py`, `router.py`,
  `test_subsonic_catalog.py`): `getMusicFolders/getArtists/getArtist/
  getAlbum/getSong/getGenres/getRandomSongs/getSongsByGenre`; required
  fields present on every payload (fact 6); zero-MA-call assertion via the
  MockMA command log.
- **Step 3 — legacy aliases + list types** (`catalog_api.py`, tests):
  `getIndexes/getMusicDirectory/getAlbumList/getAlbumList2` with the six
  supported orders + the four error-0 types + `size` clamp; cross-family
  id agreement (a `getIndexes` album id feeds `getMusicDirectory`).

## Completion Criteria

- [ ] `getArtists`/`getArtist`/`getAlbum` return the fact-6 required
      fields; every Child carries `mediaType:"song"` + `type:"music"`
      alongside `musicBrainzId` (fact 6's pairing rule) (tests).
- [ ] Cross-provider collapse observed: two `tracks` rows (spotify +
      local) sharing `mb_album_id`/`mb_artist_id` yield **one** album /
      one artist with `songCount == 2`; rows stay separate in the DB
      (invariant 4 asserted at the rows) (tests).
- [ ] Determinism: same seed → byte-equal album/artist ids across two
      calls and across a second `client` fixture (no random/state) (tests).
- [ ] `getAlbumList2` orders pinned against fixture data for all six
      supported types (alphabetical ×2, newest (created DESC =
      `date_added` lexicographic, invariant 16), frequent, highest);
      `starred`/`recent`/`byYear`/`byGenre` + unknown type → error 0
      envelope (tests; D5).
- [ ] `size=0`→error 10-style? **No**: `size` absent→10, `size>500`→500,
      `size=0`→ empty album list, HTTP 200 (fact 8 max; test pins all
      three) (tests).
- [ ] Legacy aliases agree: `getIndexes` album ids resolve through
      `getMusicDirectory` to the same Child ids `getAlbum` returns (tests).
- [ ] Zero MA calls on every catalog path (MockMA command log empty
      after the authenticated request) and `tracks` byte-identical
      pre/post (invariant 2) (tests).
- [ ] Unknown album/artist/song ids → 70 envelope; unauthenticated → 40
      (U1 regression) (tests).
- [ ] Gates: backend trio (frontend untouched — N/A).

## Errata note (2026-11-04, human decision — carried-items pass)

- **(a) `albumCount` on album-children is intentional.** The U2 review
  flagged that the value is a song count under an album-named key
  (line 62: albums as directory entries `isDir:true, albumCount`).
  Adjudicated as correct: real Subsonic servers (Subsonic, Navidrome)
  put `albumCount` on album entries under an artist directory carrying
  the album's TRACK count, and clients key on the name, not the
  semantics. Renaming to `songCount` would deviate from the de facto
  protocol. Do not "fix" this. (`catalog_api.py` carries the comment.)
- **(b) getArtists/getIndexes share the RULE, not the keys.** Both index
  endpoints apply `_index_letter` to their own source string
  (artist-group name / album first-seen stored artist). Per-entry rule
  identity is the invariant (pinned by
  `test_indexes_and_artists_share_index_letter_rule`); cross-endpoint
  letter identity is NOT required — an album merged via a shared
  `mb_album_id` can be filed under its first-seen artist's letter while
  a member artist forms no artist group at all. Accepted by human
  decision 2026-11-04; do not "unify" the endpoints by re-keying
  getIndexes off artist-group rows.
