# The HA Bridge: commands, playback events, and the playlist mirror

Operator/automation documentation for the Home Assistant add-on's event-bus
integration surfaces. Implementation lives in `backend/app/ha/` and
`backend/app/media_source/`; the frozen event names are the constants in
`backend/app/ha/events.py` — renaming one is a spec change, not a code
change.

## What this is

Sonduit runs as a Home Assistant add-on (a sidecar service): the media
metadata, smart-playlist, and offline-sync engine in front of Music
Assistant (MA) — playback and output are owned entirely by Music Assistant
and the HA `media_player` entities, never by sonduit. The HA bridge adds
three operator-facing surfaces on top, all over the existing HA websocket
connection (`homeassistant_api: true`, proxied through the supervisor's
privileged Core session): **playlist-driven playback from HA automations**
(fire a `sonduit_command` event, get exactly one `sonduit_command_result`
back), **playback events into HA** (`sonduit_playback`, fired on the same
play/skip transitions that drive the telemetry counters), and an **opt-in
playlist mirror** that reconciles sonduit playlists into Music Assistant's
builtin playlists so they appear, and play, in the HA media browser. There
are no HTTP routes in the bridge: it is HA-event-bus only.

Prerequisites: the add-on running with a resolvable HA token (the
supervisor provides `SUPERVISOR_TOKEN` when `homeassistant_api: true`), and
MA reachable at `MA_BASE_URL`. All event names, payload fields, and error
members below are greppable in `backend/app/ha/events.py`,
`backend/app/ha/bridge.py`, `backend/app/main.py`, or
`backend/app/media_source/mirror.py`.

## (a) Play a sonduit playlist from an automation (`play_playlist`)

Fire a `sonduit_command` event; the bridge validates it, plays the playlist
on a Music Assistant player by calling the frozen playback seam (the
playlist queue is **replaced**, unshuffled — the behaviour is the same one
the `/api/playback` routes use), and answers with exactly one
`sonduit_command_result` event echoing your `request_id`.

```yaml
# Automation 1 — fire the command. Replace the trigger and the ids.
alias: "Sonduit: play a playlist"
description: >-
  Start a sonduit playlist on a Music Assistant player via the
  sonduit_command event.
mode: single
trigger:
  - platform: event
    event_type: my-sonduit-play-trigger # replace with your own trigger
action:
  - service: event.fire
    data:
      event: sonduit_command
      event_data:
        action: play_playlist
        playlist_id: 3 # integer, >= 1 — do NOT quote it
        player_id: "5073952779063940565" # MA player id — quote it (a string)
        request_id: "play-3-2026-11-09" # any str of at most 64 characters
```

```yaml
# Automation 2 — listen for the result, keyed by request_id.
alias: "Sonduit: play_playlist result"
description: >-
  React to the sonduit_command_result matching our request_id: check ok
  first, then error_type on failure.
mode: queued
trigger:
  - platform: event
    event_type: sonduit_command_result
    event_data:
      request_id: "play-3-2026-11-09" # this trigger filter keys the pairing
action:
  - choose:
      - conditions: "{{ trigger.event.data.ok | default(false) }}"
        sequence:
          - service: persistent_notification.create
            data:
              notification_id: sonduit-play-result
              title: "Sonduit: playback started"
              message: >-
                action={{ trigger.event.data.action }}
                playlist_id={{ trigger.event.data.playlist_id }}
                player_id={{ trigger.event.data.player_id }}
                queue={{ trigger.event.data.queue }}
                items={{ trigger.event.data.items }}
      - conditions: "{{ not (trigger.event.data.ok | default(false)) }}"
        sequence:
          - service: persistent_notification.create
            data:
              notification_id: sonduit-play-result
              title: "Sonduit: playback failed"
              message: >-
                error_type={{ trigger.event.data.error_type }}
                error={{ trigger.event.data.error }}
```

### Command payload (`sonduit_command` → `event_data`)

The action whitelist is exactly two actions: `play_playlist` and
`sync_playlists`. Anything else is refused with `error_type:
unknown_action`.

| Field          | Required         | Type                     | Notes |
|----------------|------------------|--------------------------|-------|
| `action`       | yes              | string                   | `play_playlist` or `sync_playlists`, exact match |
| `playlist_id`  | yes (`play_playlist`) | integer >= 1        | **Not a string**: `"3"` (quoted in YAML) fails validation with `invalid_params`; booleans are rejected too |
| `player_id`    | yes (`play_playlist`) | non-empty string     | **Not a number**: unquoted digits in YAML parse as an int and fail with `invalid_params` — quote it |
| `request_id`   | no               | string, at most 64 chars | echoed back verbatim on the result; present-but-invalid (wrong type, too long) is a visible `invalid_params`, never a silent drop |

**`player_id` is the Music Assistant player id**, not the HA
`media_player.…` entity id (v1 scope; HA entity-id mapping is deliberately
out). You can read it from MA's own UI/API (`players` list). The two ids
address different systems: `player_id` (MA) picks the queue here, while
`entity_id` (HA) identifies the player in `sonduit_playback` events below.

### Result payload (`sonduit_command_result` → `event.data`)

Every delivered command produces exactly one result event, on every path
(validation failure, taxonomy failure, or success). A success carries:
`ok: true`, `action`, `playlist_id`, `player_id`, `queue` (an object with
`queue_id`, `state`, `current_index`), `items` (number of playlist items
queued), and `request_id` when one was supplied. A failure carries
`ok: false`, `error_type` (see the troubleshooting table), `error`
(message), and `request_id`/`playlist_id`/`player_id` **echoed only for the
fields that validated**. A result that cannot be delivered (the HA session
is down) is logged in the container log, not retried.

### Identity: whose playlist plays (the fact-2 note)

Per-user playlist ownership applies to commands, exactly as it does to the
REST API. What the code does (`bridge.py`): it reads the **inbound event's**
`context.user_id` and resolves it through the same user namespace as the
Ingress `X-Remote-User-Id` header; a missing, non-string, or
blank/whitespace-only value falls back to the add-on's default user
(`default`). In practice: an event you fire from **developer tools or an
automation carries the firing user's `context.user_id`**, so the playlist is
resolved **for you** — user B firing a command for user A's `playlist_id`
gets `playlist_not_found`, and playlists created through the API with no
identity belong to `default` and play when no `context.user_id` is present.
Why identity must ride the *event*: the add-on itself authenticates over the
supervisor's single privileged session, so every event **the add-on fires**
carries that session's user, never an end user — the inbound event's
context is the only place end-user identity can travel.

Security posture (documented and accepted with the design): anyone who can
fire an HA event — i.e. any automation author — can invoke the whitelisted
actions; the whitelist bounds the blast radius to "start playlist playback
on a known player".

## (b) React to playback (`sonduit_playback`)

`sonduit_playback` events are fired when the telemetry pipeline **applies**
a `play` or `skip` transition — the same transitions that move the play and
skip counters — after the DB write. Fire-and-forget: a failed event fire is
logged and never moves a counter.

```yaml
alias: "Sonduit: now playing"
description: >-
  React to sonduit_playback events. Events fire only for transitions seen
  while the add-on runs, so automations should key on time_fired.
mode: queued
trigger:
  - platform: event
    event_type: sonduit_playback
condition:
  - condition: template
    value_template: "{{ trigger.event.data.kind == 'play' }}" # or 'skip'
action:
  - service: persistent_notification.create
    data:
      notification_id: sonduit-now-playing
      title: "Sonduit: now playing"
      message: >-
        {{ trigger.event.data.artist | default('unknown artist') }} —
        {{ trigger.event.data.title | default('unknown title') }}
        ({{ trigger.event.data.provider }}/{{ trigger.event.data.provider_item_id }}
        on {{ trigger.event.data.entity_id }})
```

### Event payload (`sonduit_playback` → `event.data`)

| Field             | Always present | Notes |
|-------------------|----------------|-------|
| `kind`            | yes            | `"play"` or `"skip"` |
| `entity_id`       | yes            | the HA `media_player.…` entity the transition was observed on (not the MA `player_id`) |
| `provider`        | yes            | content provider of the item |
| `provider_item_id`| yes            | provider-side item id |
| `track_id`        | yes            | sonduit's internal track row id |
| `title`           | only when known| omitted — **never null** — when the track row has no value |
| `artist`          | only when known| omitted — never null |
| `album`           | only when known| omitted — never null |

There is deliberately **no user field**: telemetry is user-less by design,
and the field is omitted rather than guessed.

### The restart caveat (key on `time_fired`)

Events fire only for transitions observed **while the add-on is running** —
a restart misses whatever happened while it was down. And both the live
feed and the seed transitions fire (symmetry with the counters): after a
restart, "a restart may re-announce a still-playing item; automations
should key on `time_fired`". Deduplicate by `trigger.event.time_fired` (or
by a state you keep) before acting on a `play`.

### Turning playback events off

Set the add-on option `SONDUIT_HA_PLAYBACK_EVENTS: "false"` (see the
options reference below). This stops the `fire_event` frames entirely;
**telemetry counters are unaffected** — the play/skip counting path does
not depend on the event path.

## (c) Mirror playlists into the media browser (`SONDUIT_MA_PLAYLIST_MIRROR`)

HA media sources can only be implemented by integrations, and the
`/media`-folder workaround is a verified dead end, so "playlists as media
sources" is delivered honestly: sonduit reconciles its playlists into Music
Assistant's **builtin** playlists, which the `music_assistant` integration
already surfaces — and plays — in the HA media browser. Sonduit never
composes a per-item URL anywhere in this flow; playback of a mirrored
playlist is MA's own first-class playlist flow.

### Enable it

In Home Assistant: **Settings → Apps → Sonduit → Configuration**, set

```yaml
SONDUIT_MA_PLAYLIST_MIRROR: "true"
```

and restart/reload the add-on. The Supervisor writes the configured options
to `/data/options.json`; the image's entrypoint (`app/ha_options.py`)
applies every non-blank string option as the environment variable of the
same name before the app starts. Per the add-on config
(`app/config.yaml`), this is "**the intent's ONLY MA-write surface** — it
writes sonduit playlists into MA builtin playlists — so it defaults OFF
(invariant 20); `\"true\"` opts in." That is the whole reason the default
is `"false"`: everything else in this bridge only *reads* MA.

### What you get

For every sonduit playlist of every user, MA gains a builtin playlist named

```text
sonduit · <name> · #<playlist_id>
```

(the ` · ` parts are the U+00B7 middle dot, spaces included; `<name>` is
sanitized for MA's safe-name rule: `/` and `\` become `-`, `..` runs
collapse). The `#<playlist_id>` suffix is stable across renames and unique
across users — it is what the reconciler matches on. You find the playlists
in the media browser under the **Music Assistant** source, and they play
through MA like any other playlist.

### Forcing a sync: the `sync_playlists` command

Mutations sync automatically (triggers below); `sync_playlists` forces a
re-reconcile on demand, same fire pattern as `play_playlist`:

```yaml
alias: "Sonduit: sync playlists now"
description: >-
  Ask sonduit to re-reconcile its playlists into MA builtin playlists.
mode: single
trigger:
  - platform: event
    event_type: my-sonduit-sync-trigger # replace with your own trigger
action:
  - service: event.fire
    data:
      event: sonduit_command
      event_data:
        action: sync_playlists
        request_id: "sync-2026-11-09-1" # playlist_id/player_id are not used here
```

Result semantics are different from `play_playlist`: the command answers
`{ok: true, action: "sync_playlists"}` (plus your `request_id`)
**immediately** — the sync runs in the background, and there is **no
completion event**. Observe the result in the media browser (or the
container log), not on the event bus. If the mirror option is off, the
action is not offered: you get `error_type: disabled` with
`error: "playlist mirror option is off"`.

### Triggers and coalescing

A background sync is requested: at **startup** (scheduled, never awaited —
app start does not block on MA), after every successful **playlist
mutation** on both surfaces (the `/api/playlists` routes — create,
rename/rules, delete, add item, remove item, reorder — and the Subsonic
playlists mutators), and by the **`sync_playlists`** command.
Coalescing: at most one sync runs at a time, and any number of requests
during a run collapse into a single pending re-run — rapid mutations
produce at most one extra sync, and the mutation route is never blocked by
the mirror.

### Reconciliation semantics — read this before editing in MA

* **Sonduit is the source of truth.** Any drift on an existing mirrored
  playlist — renamed, membership or order changed, or deleted in MA — is
  repaired by **delete-and-recreate** on the next sync. **MA-side edits are
  reconciled away**; do not hand-edit mirrored playlists expecting them to
  survive.
* **Unchanged means zero writes.** An item whose marker *and* ordered track
  URI list match what MA itself reports is untouched — a second (or
  cold-start) sync issues no write commands at all.
* **Deletions become strays.** When you delete a playlist in sonduit, its
  mirrored copy is removed on the next sync. Malformed `sonduit · ` names
  without the ` · #<id>` suffix are treated as strays and removed too.
* **Documented limit:** if you rename a mirrored playlist **out of the
  `sonduit · ` namespace in MA**, the reconciler no longer recognises it —
  it filters its own namespace for safety (it never touches playlists that
  are not its own), so a fresh mirror is recreated and the renamed item is
  **orphaned in MA**. Remove such leftovers by hand.
* **Smart playlists are computed at sync time** with the same compiler the
  playback plan uses — mirrored smart-playlist membership is only as fresh
  as the last sync (fire `sync_playlists` after changing rules if you need
  it immediately).

## Options reference

Both gates are HA add-on options (`app/config.yaml` `options:` + `schema:`,
both `str`), consumed by the app itself via `/data/options.json` →
`app/ha_options.py` → environment (invariant 20). Parse rules (in
`app/main.py`): the value is stripped and lower-cased; recognized values
are `true`/`false`; **an unparseable value falls back to the option's code
default with exactly one logged WARNING naming the value** (visible in the
add-on's container log).

| Option                        | Config default | Unset/blank | Unparseable (e.g. `"yes"`) | Effect |
|-------------------------------|----------------|-------------|----------------------------|--------|
| `SONDUIT_HA_PLAYBACK_EVENTS`  | `"true"`       | on          | on + named WARNING         | gates `sonduit_playback` emission only; telemetry counters are unaffected either way. `app/config.yaml` WHY: the events carry title/artist/album metadata that "leaves the container to HA, privacy-relevant, hence a toggle" |
| `SONDUIT_MA_PLAYLIST_MIRROR`  | `"false"`      | off         | off + named WARNING        | gates the mirror — the intent's only MA-write surface, "so it defaults OFF (invariant 20)" |

While the mirror option is off the coordinator is never constructed, so the
add-on issues zero `music/playlists/*` commands; while the playback-events
option is off, no `fire_event` frame for `sonduit_playback` is sent.

## Troubleshooting: the `sonduit_command_result` error taxonomy

Every failure answers exactly one result event with one of these
`error_type` members (frozen taxonomy). Check `ok` first, then branch on
`error_type`.

| `error_type`         | Meaning | What to check |
|----------------------|---------|---------------|
| `invalid_params`     | Payload failed validation: `action` not a string; `request_id` not a str of ≤ 64 chars; `playlist_id` not an int ≥ 1; `player_id` not a non-empty string (per-action requirements) | YAML types: `playlist_id` must be **unquoted** (int), `player_id` must be **quoted** (string). The result echoes the fields that did validate |
| `unknown_action`     | `action` is a string outside the whitelist | Only `play_playlist` and `sync_playlists` exist; exact match, case-sensitive |
| `playlist_not_found` | No playlist with that id for the resolved user (per-user ownership: another user's playlist looks exactly like a nonexistent one) | The `playlist_id`, and **who fired the event** — the playlist must belong to the firing user (or to `default` when no `context.user_id` rode the event) |
| `player_not_found`   | The MA player id is unknown | You passed the MA player id, not an HA `media_player.…` entity id, and the player still exists in MA |
| `ma_unreachable`     | Transport error: MA could not be reached at all | Is MA running? `MA_BASE_URL` option correct? Network path from the add-on to MA |
| `ma_error`           | MA was reached but **refused the command** (API error, including authentication failure) | `MA_ACCESS_TOKEN` option (expired/wrong?), MA's own logs; if the option is empty at all, the app's **Status** page says so and [`docs/ma-auth.md`](ma-auth.md) explains why a token is unavoidable for an app |
| `disabled`           | The action is registered but not offered — `sync_playlists` while the mirror option is off | Set `SONDUIT_MA_PLAYLIST_MIRROR: "true"` and restart the add-on |
| `internal`           | Unexpected handler failure; logged with the exception in the container log | Read the add-on container log around the command time; this one is a bug report, not a config fix |

There is deliberately **no** `bridge_disabled`/`ha_unreachable` member: a
bridge without a live HA listener never receives commands at all, so it can
never answer — and a *result delivery* failure (HA dropped the fire) is
logged, not reported on the bus. If you fire a command and see **no**
result event within a second, the add-on is not connected to HA (check the
container log), rather than having answered with an error.

## Manual smoke checklist — NOT VERIFIED by the test suite

The test suite covers all of this against mocked HA/MA; the checks below
are **live container/human work**, excluded from unattended runs by the
tests-only device policy. Nothing here has been executed against a real
HAOS install — in particular the supervisor-admin-session inference (that
the proxied app session may fire and subscribe custom event types) is a
**source-proven inference**, and steps 2 and 5 are its confirmation.

- [ ] **Install** the add-on on HAOS (Settings → Apps → Sonduit), start it,
      and confirm the container is running/healthy.
- [ ] **Fire a command from dev-tools:** Developer tools → Actions →
      *Fire event*, type `sonduit_command`, data
      `{"action": "play_playlist", "playlist_id": <id>, "player_id": "<MA player id>", "request_id": "smoke-1"}`.
      In Developer tools → Events → *Listen to events*, confirm exactly one
      `sonduit_command_result` arrives with `ok: true` and
      `request_id: "smoke-1"`. **This is the live confirmation of the
      supervisor admin session** (custom-type fire + result delivery).
- [ ] **Confirm the MA player starts:** the target player's queue is
      replaced with the playlist (unshuffled) and playback begins.
- [ ] **Exercise failures:** replay with a bogus `playlist_id` → one result
      with `playlist_not_found`; a bogus `player_id` → `player_not_found`;
      an unregistered `action` → `unknown_action`.
- [ ] **Playback events:** with `SONDUIT_HA_PLAYBACK_EVENTS: "true"`, play
      and then skip a track through MA; the events listener shows
      `sonduit_playback` for each, carrying `kind`/`entity_id`/`provider`/
      `provider_item_id`/`track_id` (plus `title`/`artist`/`album` when
      known). After an add-on restart while something is playing, expect a
      possible re-announced `play` — key on `time_fired`.
- [ ] **Enable the mirror:** set `SONDUIT_MA_PLAYLIST_MIRROR: "true"`,
      restart, and confirm `sonduit · <name> · #<id>` playlists appear under
      the Music Assistant source in the **media browser** and **play**
      through MA. **This is the live confirmation of facts 5/13** (real MA
      writes, real browser surfacing).
- [ ] **Sync command:** fire `sync_playlists`; the result is `ok: true`
      immediately with no completion event; the browser reflects any
      pending change shortly after (background sync).
- [ ] **Reconciliation:** edit a mirrored playlist in MA → next sync
      (mutate any playlist, or fire `sync_playlists`) reverts it; rename
      one out of the `sonduit · ` namespace → a fresh mirror reappears and
      the renamed copy is orphaned (documented limit).
- [ ] **Option fallbacks:** set an option to an unparseable value (e.g.
      `"yes"`), restart, and read the container log for the named WARNING:
      `SONDUIT_HA_PLAYBACK_EVENTS=... is neither 'true' nor 'false'; using
      the default (on)` (mirror: `... using the default (off)`).
- [ ] **Playback events off:** set `SONDUIT_HA_PLAYBACK_EVENTS: "false"`;
      no further `sonduit_playback` events fire, while telemetry counters
      keep advancing (they are independent of the event path).

## Where these names live (review grep map)

| Surface | Source of truth |
|---|---|
| `sonduit_command`, `sonduit_command_result`, `sonduit_playback` | `backend/app/ha/events.py` |
| actions, command/result fields, error taxonomy, identity resolution | `backend/app/ha/bridge.py` |
| `sonduit_playback` payload contract, both option parse helpers | `backend/app/main.py` |
| `sonduit · ` marker, sanitize/reconcile/coalescing | `backend/app/media_source/mirror.py` (+ `__init__.py` trigger glue) |
| option defaults + WHY comments | `app/config.yaml` |
