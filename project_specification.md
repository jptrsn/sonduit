# AI-DLC Project Specification: Universal Media Metadata, Smart Playlist & Sync Engine (Home Assistant App)

## 1. Project Brief & Core Architecture

### Overview
This project is a containerized **Home Assistant App** (sidecar service) exposed via **Home Assistant Ingress**. It functions as an independent metadata, playlist management, and offline synchronization engine that integrates with **Music Assistant** and its underlying media providers. 

The application architecture strictly decouples its concerns:
* **Playback & Output:** Handled entirely by Music Assistant and Home Assistant media player entities.
* **Control & Sync Clients:** Independent, non-interdependent client applications (e.g., dedicated remote control apps vs. dedicated offline sync/playback apps for Android and iOS).
* **Provider Abstraction & Lazy Indexing:** Browses and searches arbitrary Music Assistant providers dynamically. Items are indexed into the local SQLite database *lazily* only upon explicit user interaction (first play, rating assignment, or inclusion in a playlist). This lazy insertion moment establishes the precise UTC `date_added` timestamp.

```
┌───────────────────────────┐    ┌───────────────────────────┐
│ Remote Control Client App │    │ External Apps / Scrobblers│
│ (Independent iOS/Android) │    │ (Optional Scrobble API)   │
└─────────────┬─────────────┘    └─────────────┬─────────────┘
              │                                │
              │ (Control API)                  │ (Scrobble Payload)
              ▼                                ▼
┌────────────────────────────────────────────────────────────┐
│              Home Assistant App (Sidecar)                  │
│                                                            │
│  ┌────────────────────────┐    ┌────────────────────────┐  │
│  │ Event Listener &       │    │ Playlist Engine        │  │
│  │ Scrobble Ingestion     │    │ (Smart & Static + UI)  │  │
│  └──────────┬─────────────┘    └────────────┬───────────┘  │
│             │                               │              │
│  ┌──────────▼─────────────┐    ┌────────────▼───────────┐  │
│  │ SQLite Metadata DB     │    │ Ingress Web UI &       │  │
│  │ (WAL Mode, Lazy Index) │    │ iTunes-Parity Explorer │  │
│  └────────────────────────┘    └────────────────────────┘  │
└──────────────┬──────────────────────────────┬──────────────┘
               │                              │
               ▼                              ▼
┌───────────────────────────┐    ┌───────────────────────────┐
│ Home Assistant / Mass API │    │ Configured Music          │
│ (Provider Integration)    │    │ Assistant Providers       │
└───────────────────────────┘    └───────────────────────────┘
```

---

## 2. User Stories

### Provider Configuration & Expandable Explorer
* **US-01:** As a user, I want to configure which active Music Assistant providers the app pulls from (defaulting to all active providers) to define my searchable catalog scope.
* **US-02:** As a user, I want an interactive web frontend accessible via Home Assistant Ingress featuring an expandable tree view of all connected providers, allowing me to browse directories, artists, albums, and tracks directly.

### Library View & Artwork Support
* **US-03:** As a user, I want a dedicated "Library" view that lists all tracks currently written to the local SQLite database, complete with corresponding artwork rendered inline (leveraging Music Assistant provider image URLs).
* **US-04:** As a user, I want ratings stored on a 0–100 numerical scale that are rendered visually in the UI as a 0–5 star rating supporting half-star increments.

### Static & Smart Playlists (iTunes Parity)
* **US-05:** As a user, I want tracks to be indexed into the local SQLite database *lazily* (only when first played, rated, added to a playlist, or explicitly managed), preventing database bloat.
* **US-06:** As a system, capturing a track's lazy insertion moment must record its precise UTC `date_added` timestamp.
* **US-07:** As a user, I want to create manual static playlists from a dedicated playlist view or instantly via a **context menu** on any individual track row.
* **US-08:** As a user, I want to create and manage rules-based dynamic smart playlists (supporting nested boolean logic and limits) using a Material modal rule editor.

### Telemetry & External Scrobbling
* **US-09:** As a user, I want the system to passively monitor Home Assistant playback events, updating metrics (`play_count`, `skip_count`, `last_played`, `last_skipped`) asynchronously. (Inbound external scrobble ingestion — e.g., pulling Last.fm history — is parked in the intent backlog; see §7.)
* **US-10:** As a user, I want independent mobile client apps to securely connect via dedicated APIs to sync playlists for offline use and push background playback telemetry upon reconnection.

---

## 3. System Requirements

### Functional Requirements (FR)

#### FR-1: Material UI Layout & iTunes-Parity Workflows
* **FR-1.1 (Three-Pane Layout & Providers Tree):** The Ingress web frontend MUST utilize a Material component library implementing a three-pane layout: a persistent left navigation drawer (Library, Expandable Providers Tree View for browsing/searching connected providers, Smart Playlists, Static Playlists), a top search/app bar, and a central data table.
* **FR-1.2 (Library Track View & Artwork):** The Library view MUST display all lazy-indexed tracks from SQLite in a virtualized data table, including inline rendering of album artwork thumbnails fetched via Music Assistant provider endpoints.
* **FR-1.3 (Ratings Interpolation):** Track ratings MUST be stored in SQLite as integers from `0` to `100` and rendered in the UI as 0–5 stars supporting half-star increments (`0, 10, 20, ..., 100`).
* **FR-1.4 (Static Playlists & Context Menu):** Users MUST be able to create, rename, reorder, and delete static playlists, as well as add tracks directly via a right-click or overflow **Context Menu** on any track row.
* **FR-1.5 (Smart Playlist Rule Editor):** The UI MUST provide a Material modal dialog for constructing nested boolean rules (`Match ALL`, `Match ANY`) and item limits, saving rule definitions as structured JSON.
* **FR-1.6 (Data Table Virtualization):** The central track list MUST implement virtual scrolling (`cdk-virtual-scroll` or equivalent) to render high-volume query results smoothly without browser performance degradation.

#### FR-2: SQLite Schema, Scaling & Lazy Indexing
* **FR-2.1 (WAL Mode & Performance Pragmas):** The SQLite engine MUST initialize with Write-Ahead Logging (`PRAGMA journal_mode=WAL`), normalized junction tables, and covering compound indexes (`idx_tracks_provider_item`, `idx_smart_playlist_filter`).
* **FR-2.2 (Lazy Insertion Trigger):** A track record MUST be inserted into the local SQLite database *only* upon: (a) explicit inclusion in a static or smart playlist, (b) assignment of a user rating, or (c) initiation of a tracked playback/scrobble event.
* **FR-2.3 (Date Added Capture):** The lazy insertion routine MUST stamp the exact UTC timestamp as the track's `date_added` attribute.
* **FR-2.4 (External Scrobble Ingestion) — DEAD (2026-11-24; never in v1):** Was: inbound-only scrobble ingestion updating `last_played`/`play_count` from external timestamps. Killed by the 2026-11-24 human decision after Last.fm announced charging for API access (the only viable mechanism, `recenttracks` polling, became paid-only; no public webhook ever existed). Invariant 13 stands; see the backlog's Parked list and the dead-noted elaboration report. Do not re-open without evidence of free non-commercial API access.

#### FR-3: Client APIs & Sync Engine
* **FR-3.1 (REST / Subsonic APIs):** The app MUST expose secure REST and Subsonic-compatible endpoints for playlist fetching, track catalog queries, offline file sync manifests, and background scrobble batch reconciliation.

### Non-Functional Requirements (NFR)
* **NFR-1 (Resource Efficiency):** By utilizing lazy indexing and WAL mode, the SQLite metadata database MUST maintain a lightweight disk footprint and support high-concurrency read/write operations appropriate for home servers.
* **NFR-2 (UI Responsiveness):** Ingress UI search, tree-node expansion, and browse requests querying external provider APIs must return results smoothly without blocking background database or event-listener loops.

---

## 4. Database Schema Blueprint (SQLite)

```sql
-- Main Lazy-Indexed Tracks Table (0-100 Rating Scale)
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    provider_item_id TEXT NOT NULL,
    title TEXT NOT NULL,
    artist TEXT,
    album TEXT,
    duration INTEGER,
    artwork_url TEXT,                  -- Cached or resolved provider artwork link
    rating INTEGER DEFAULT 0,          -- Stored as 0 to 100 integer (interpolated to 0-5 stars)
    play_count INTEGER DEFAULT 0,
    skip_count INTEGER DEFAULT 0,
    date_added DATETIME NOT NULL,      -- Set on lazy insertion (UTC)
    last_played DATETIME,
    last_skipped DATETIME,
    CONSTRAINT uq_provider_track UNIQUE (provider, provider_item_id)
);

-- Compound Indexes for Scaling & Smart Playlist Queries
CREATE UNIQUE INDEX IF NOT EXISTS idx_tracks_provider_item ON tracks(provider, provider_item_id);
CREATE INDEX IF NOT EXISTS idx_smart_playlist_filter ON tracks(rating, play_count, last_played, date_added);

-- Playlists Table (Static and Smart)
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    is_smart BOOLEAN DEFAULT 0,
    rules_json TEXT,                   -- JSON rule structure for smart playlists
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);

-- Junction Table for Static Playlist Items
CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id INTEGER NOT NULL,
    track_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, track_id),
    FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
);
```

---

## 5. Guidance for Agentic IDE Sessions

When implementing this specification in an agentic coding environment, adhere to the following workflow steps:

1. **Backend Foundation (FastAPI & SQLite):**
   * Initialize the FastAPI application structure along with a database module that enforces SQLite WAL mode (`PRAGMA journal_mode=WAL;`) and sets up the schema defined in Section 4.
   * Implement a provider abstraction layer that connects to Music Assistant's REST/WebSocket APIs based on user configuration (defaulting to all active providers).
2. **Lazy Indexing & Scrobble Pipeline:**
   * Write core database helper functions handling lazy insertion: verify if `(provider, provider_item_id)` exists; if not, insert a new row stamping `date_added = CURRENT_TIMESTAMP`.
   * Implement event listener hooks and the optional scrobble webhook endpoint to update `play_count`, `skip_count`, and timestamps asynchronously.
3. **Smart & Static Playlist Engines:**
   * Implement a JSON-to-SQL rule compiler for smart playlists that safely evaluates nested `ALL`/`ANY` clauses against the `tracks` table.
   * Build CRUD endpoints for static playlists and their junction items.
4. **Material Frontend (Ingress UI):**
    * Scaffold the frontend using a Material component library (e.g., Angular Material or MUI) configured for Home Assistant Ingress.
    * Build the three-pane layout: Left Navigation (Library, Expandable Providers Tree, Playlists), Top App Bar, and Virtualized Data Table with artwork rendering, rating star interpolators, and row context menus.

---

## 6. Design Decisions (agreed 2026-10-10)

1. **Multi-user data model (schema-level, now):** `tracks` remain a single global catalog. Per-user state lives in user-scoped tables: `user_ratings (track_id, user_id, rating 0-100)` and `playlists.user_id`. `user_id` is derived from the Ingress `X-Remote-User-Id` header; single-user installs resolve to one default user. Global `play_count`/`skip_count` stay on `tracks` for v1; per-user event history is a later intent (needed for per-user affinity).
2. **Entity resolution:** anchor on MusicBrainz IDs when available (MA local-file metadata carries MB IDs); `tracks` gain optional `mb_track_id`, `mb_album_id`, `mb_artist_id`. Fallback matching: normalized title/artist/album + duration bucket. Cross-provider duplicates are collapsed in UI, not in the `tracks` table (one row per provider item; grouping happens in queries).
3. **Playback plan API (provider-agnostic streaming):** a single seam endpoint (`GET /api/playback-plan?playlist_id=…`) returns an ordered array of `{track, provider, provider_item_id, stream_url, duration, artwork_url, next_hint}`. Stream URLs are short-lived, resolved through Music Assistant — sonduit never re-streams or buffers audio. The mobile client and the Subsonic layer both build on this seam.
4. **Offline file sync scope:** local-library files only — what MA can legitimately hand out. Manifest carries checksum + mtime; delta sync with size budgets, resume, WiFi-only option. No offline download of licensed streams (Spotify/Tidal/etc.) — out of scope, licensing.
5. **HA ecosystem integration:** `homeassistant_api: true`; playlists exposed as HA media sources + a `play_playlist` service; playback events emitted as HA events for user automations.
6. **Stack:** backend FastAPI + aiosqlite (WAL) + Pydantic v2, packaged as a Home Assistant App (config.yaml + Dockerfile) in this repo. Frontend: React + Vite + MUI (Material) SPA served by FastAPI under the Ingress path; row virtualization via @tanstack/react-virtual. Mobile clients (iOS/Android) are separate, non-interdependent projects consuming the client APIs.
7. **Subsonic compatibility:** full Subsonic API layer (not just "compatible endpoints") to unlock mature third-party clients (Symfonium, Ultrasonic, DSub), which also provide offline download for local files.

## 7. AI-DLC Intent Backlog

| # | Intent slug | Summary | Status |
|---|-------------|---------|--------|
| 1 | `backend-foundation` | FastAPI scaffold, HA app packaging, SQLite WAL schema, Music Assistant provider abstraction, provider config | **done** |
| 2 | `lazy-indexing-telemetry` | HA playback event listener, metrics pipeline, lazy-insertion routine | queued |
| 3 | `playlist-engine` | Static playlist CRUD + smart playlist JSON→SQL rule compiler | queued |
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | queued |
| 5 | `playback-plan-api` | Provider-agnostic playback plan + stream URL resolution, quality/source preferences | queued |
| 6 | `subsonic-api` | Full Subsonic-compatible API layer | queued |
| 7 | `ha-media-player-bridge` | Playlists as HA media sources, `play_playlist` service, playback events | queued |
| 8 | `local-file-sync` | Manifest-based offline sync of local-library files to clients | queued |
| 9 | `multi-user-ui-stats` | Per-user surfacing, affinity score + "Surprise me", listening stats | queued |

**Parked (explicitly out of the v1 sequence):**
* **External scrobble ingestion (inbound-only)** — **DEAD (2026-11-24)**: Last.fm announced charging for API access; the polling-only concept is retired permanently (see backlog Parked list; invariant 13).
* Read-only playlist share links · M3U import/export · lyrics display · scheduled playback · DB export/import · provider health page.