# First install on Home Assistant: the operator runbook

The end-to-end runbook for getting Sonduit running on a real Home Assistant OS
instance — the steps, the exact commands, and the observable that tells you each
one worked. It is written to be followed top to bottom with no open questions:
everything that needs a human (repository and package visibility, the image tag,
the option values, the two blocker-file operator duties) is a numbered step here
with its expected result.

Companion docs, each authoritative for its own surface:
[`docs/ma-auth.md`](ma-auth.md) (why a token is needed and how sign-in works),
[`docs/ha-bridge.md`](ha-bridge.md) (the `sonduit_command` / `sonduit_playback`
event contract), [`docs/offline-sync.md`](offline-sync.md) (the `/api/sync`
surface and its media-map semantics), [`docs/listening-stats.md`](listening-stats.md)
(stats and the Surprise Me draw).

**Human duties live on the distribution-duties issue #79** — repository
visibility, the `vX.Y.Z` tag, making the ghcr package public, and executing this
runbook on the operator's own HAOS instance (the MVP trial). Nothing in this file
has been executed against a real install: this repo's verification policy is
tests-only, so every "expected result" below is the answer a test-verified route
or a cited primary source says you should see, not an observation from a live
HAOS box. See [NOT VERIFIED](#not-verified-by-the-test-suite).

## Contents

1. [Prerequisites](#1-prerequisites)
2. [Human gates (distribution-duties issue #79)](#2-human-gates-distribution-duties-issue-79)
3. [Add the repository and install](#3-add-the-repository-and-install)
4. [Options](#4-options-configuration-ui-only)
5. [Smoke checklist](#5-smoke-checklist)
6. [Upgrade path](#6-upgrade-path)

---

## 1. Prerequisites

| Requirement | Why |
|---|---|
| Home Assistant **OS** or **Supervised** | Apps are a Supervisor feature. Container installs of HA Core have no app store and no `SUPERVISOR_TOKEN`. |
| The [Music Assistant](https://music-assistant.io/) **app/add-on installed and onboarded** | Sonduit owns metadata, playlists and sync only; playback and output are MA's and the `media_player` entities'. With no MA server there is nothing to browse or play. |
| At least one MA player you can play to | Step 5.7's playback check needs a real queue target. |
| Your library visible to MA (a `filesystem_local` provider scanned) | Only needed for the offline-sync half of the smoke list (steps 5.8–5.10); the metadata/playlist/stats half works without local files. |
| A shell with `docker`, `gh` (CLI), `curl` and `jq` | §2's visibility gates and the §5 API checks are written as commands you can paste; the rest is the HA UI. |

**MA onboarded** means: MA's own UI is reachable, you have signed in to it at
least once, and the Music Assistant integration in HA is set up (HA discovers the
add-on automatically; accepting the discovered entry is one click). Sonduit
cannot borrow that integration's credentials — `docs/ma-auth.md`'s F1–F4 explain
why the token handoff is closed to third-party apps — but the player entities and
the browser you use to check step 5.7 come from it.

### Do not update Music Assistant mid-trial

All the MA behaviour this repo depends on is pinned to **MA 2.10.6 / 2.10.13
sources**, and the B3 path-composition facts were live-verified on the HA
add-on at **2.10.13**
([`.agent/reports/pr53-b3-fork-a-amendment-proposal.md`](../.agent/reports/pr53-b3-fork-a-amendment-proposal.md)
§2, facts E1–E7, and §5's operator inventory). Blocker B2 is the same class of
dependency: MA 2.10.x has no per-item full-track stream-URL command, and the
whole playback design rests on that.

A version jump re-opens all of it. If you must update MA, re-run the
amendment's fact-refresh procedure first:

1. Re-pin the load-bearing hunks at the new tag
   (`providers/filesystem_local/__init__.py`: the track-mapping builder,
   `_track_representative_path`, `resolve`; `controllers/config/providers.py`:
   the setup-value reader).
2. Re-do the two-curl observation from §5.8 against the add-on and confirm the
   track mapping still answers `url: null` with a relative `item_id`, and that
   `config/providers/get` still carries no `setup_data` and no `values.path`.
3. Re-anchor the citations in `.agent/reports/pr53-b3-fork-a-amendment-proposal.md`
   §2, invariant 32 in `.agent/invariants.md`, and blocker B3's closure record in
   `.agent/blockers.md` (all three are human-owned files — that refresh is a
   human edit, and #79 tracks the MA version-hold duty).

> Note on the version number: the unit spec's frozen contract says the B3
> amendment "ran live on 2.10.14". Every record this repo held before this
> runbook says the add-on observed on 2026-11-25 was **2.10.13** (amendment §2 and
> §5, invariant 32, B3's closure text) — `git grep -c 2.10.14 8287b89` hits exactly
> one file, that unit-spec line — while #79's version-hold duty says the installed
> add-on is 2.10.14 today. Treat **2.10.13**
> as the version the facts were verified against, and the version hold as
> "don't move off what is installed during the trial"; confirm the installed
> version in Settings → Apps → Music Assistant before you start, and report it
> on #79 rather than assuming it.

---

## 2. Human gates (distribution-duties issue #79)

The Supervisor clones app repositories **unauthenticated** and pulls their images
**without credentials**, so both the repository and the ghcr package must be
public (intent F7/F10 in
[`.ai-dlc/app-distribution/intent.md`](../.ai-dlc/app-distribution/intent.md)).
A package created by a workflow run on a private repository stays private until
published, independently of the repository's visibility.

Run these four gates in order. Each has an observable.

### 2.1 The repository is public

```sh
gh repo view jptrsn/sonduit --json visibility -q .visibility
```

**Expected:** `PUBLIC`. An unauthenticated clone must also work — this is
literally what the Supervisor does:

```sh
git ls-remote https://github.com/jptrsn/sonduit.git HEAD
```

**Expected:** one line, `<sha>	HEAD`, and no credential prompt.

### 2.2 `repository.yaml` is present at the root **of the ref the install clones**

Without it the Supervisor does not load the repo as an app source at all, so
nothing in `app/` is reachable from the store — and the file it reads is the one
on **the ref it cloned**, not the one on `develop` because that is where you
happen to be working.

The clone ref is settled by what you paste in §3.1. The Supervisor parses the
source string with
[`RE_REPOSITORY = ^(?P<url>[^#]+)(?:#(?P<branch>[\w\-]+))?$`](https://github.com/home-assistant/supervisor/blob/4ac7f7dcf08abb6ae5a018536e57d078ace046c8/supervisor/validate.py#L40)
and then runs
`git.Repo.clone_from(url, …, branch=self.branch, depth=1)`
([`store/git.py`](https://github.com/home-assistant/supervisor/blob/4ac7f7dcf08abb6ae5a018536e57d078ace046c8/supervisor/store/git.py#L62-L78)).
**No `#branch` ⇒ `branch=None` ⇒ git clones the repository's HEAD**, i.e. its
*default* branch — which is not necessarily `main`, and for this repository today
is `develop`. So:

```sh
# what the default branch actually is — the ref a bare paste clones
git ls-remote --symref https://github.com/jptrsn/sonduit.git HEAD

# the manifest ON THAT REF (substitute the ref the line above reports)
curl -fsSL https://raw.githubusercontent.com/jptrsn/sonduit/develop/repository.yaml
```

**Expected:** `ref: refs/heads/develop` (the fallback for an unnamed paste), and
then `name: "Sonduit"`, `url: "https://github.com/jptrsn/sonduit"`, and a
`maintainer:` line. (Landed with U02; the file is pinned by
`backend/tests/test_app_packaging.py`.)

**Do not add `#branch` casually.** It is the single most consequential character
in §3.1's paste. Today `main` is a pre-factory-transition commit (`cb367322`) that
has **no `repository.yaml` and no `app/`** — check it yourself with
`curl -fsSL https://raw.githubusercontent.com/jptrsn/sonduit/main/repository.yaml`,
which answers `404`. An installer who typed `…sonduit#main` before #79's
`release/v1.0.0` merge gets a source that loads nothing, and the store reports it
as a repository error, not a missing manifest. Keep the paste unbranched (HEAD)
until the release merge puts `repository.yaml` on `main`; after that, an
explicit `#main` is the *more* reproducible choice, because HEAD is whatever the
maintainer last set as default.

### 2.3 The image tag was pushed **by tag**

The image is built only by `.github/workflows/build-image.yaml`, which triggers on
`push: tags: ['v*']` (plus `workflow_dispatch`) — pushing a branch never builds
anything. The pushed tag must equal `version:` in `app/config.yaml` (the
workflow's own guard fails it otherwise), so a release is two coordinated edits:
the version bump PR, then the tag on that commit.

```sh
gh release list --repo jptrsn/sonduit --limit 3
gh run list --repo jptrsn/sonduit --workflow build-image.yaml --limit 3
```

**Expected:** the tag exists and the matching `Build image` run is `success`.
Open the run and confirm `prepare`'s *Version guard* step printed
`Tag vX.Y.Z matches the app/config.yaml version X.Y.Z.` — that is the three-way
version match (config version, image tag, `io.hass.version` label) holding.

### 2.4 The ghcr package is public (F10)

The package does not exist until the first build finishes. Then either route:

```sh
gh api -X PATCH /user/packages/container/sonduit -f visibility=public
```

or the web UI: github.com → your avatar → **Settings** → **Packages** →
**sonduit** → Package settings → **Change visibility** → **Public** (the UI asks
you to type the package name to confirm).

**Anonymous pull check** — this is the gate that matters, because it is exactly
what the Supervisor does:

```sh
docker pull ghcr.io/jptrsn/sonduit:latest
```

**Expected:** it pulls without ever prompting for a username or password, ending
with `Status: Downloaded newer image for ghcr.io/jptrsn/sonduit:latest` (or
`Image is up to date`). A `denied: requested access to the resource is denied`
or an authentication prompt means the package is still private — the store
install in §3 will fail at "Pulling image" with no more information than that.

---

## 3. Add the repository and install

### 3.1 Add the source

[![Open your Home Assistant instance and show the add app repository dialog.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjptrsn%2Fsonduit)

Or by hand: **Settings → Apps → ⋮ (top right) → Repositories → Add**, paste

```
https://github.com/jptrsn/sonduit
```

and confirm.

**Paste it; do not retype it.** The typed string is both the source's identity
and its clone URL — the source ID is `sha1(source)[:8]` of what you typed
(lowercased first, so capitalisation is free) and git clones from that same
string, minus an optional `#branch` suffix. A trailing slash or a `#branch`
therefore makes it a *different* source (intent F7). The badge above uses the
same URL as the README's badge so the two paths land on one source.

**Expected:** the dialog closes without an error, and the Apps store gains a
**Sonduit** section listing one app ("Sonduit — Media metadata, smart-playlist,
and offline-sync engine…").

If it errors instead: the repository is not public (2.1), or the URL you typed
isn't cloneable (2.1's `git ls-remote` reproduces the Supervisor's failure in
your shell).

### 3.2 Install

Open **Settings → Apps → Sonduit → Install**.

**Expected:** the app's page opens with a **Start app** action, and the image
pulls from `ghcr.io/jptrsn/sonduit`. If instead you get a pull failure, go back
to 2.3 (the tag doesn't exist) or 2.4 (the package is private) — the Supervisor
does not tell you which.

### 3.3 Start it and confirm the panel

Start the app. Then reload HA's sidebar (browser refresh) and look for the
**Sonduit** panel item (`panel_title: Sonduit`, `panel_icon: mdi:music`).

**Expected:** clicking it opens the SPA — an app bar carrying the view title and a
search field, a drawer whose sections are **Library**, **Listening stats**, and
**Status** (plus the playlists tree), and the identity chip at the end of the
toolbar — served under the HA ingress path. Views are hash routes
(`#/library`, `#/stats`, `#/status`), so the panel URL never changes on
navigation. This is invariant 14's observable: the app serves the SPA and every
`/api/*` route both bare and under the `X-Ingress-Path` prefix, so the panel needs
no path configuration.

If the panel is missing or blank: check the app's **Log** tab for
`serving static from /app/frontend/dist` (invariant 24 — "which dir won" is
deliberately answerable from the log). A panel that loads but whose data panes
all fail is almost always the missing MA token — §4.2.

---

## 4. Options (configuration UI only)

Every option is set in the app's configuration UI and nowhere else:
**Settings → Apps → Sonduit → Configuration** tab, then **Save** and restart the
app. There is no YAML to edit and no shell to drop into.

Why the UI is the only supported door: the Supervisor writes the configured
options to `/data/options.json`, and the image's own entrypoint
(`backend/app/ha_options.py`) applies every non-blank option to the environment
under its own name before execing uvicorn (invariant 20). Anything set by another
route — a compose `environment:` block, a manual `docker run -e` — is invisible
to that bridge and is not a tested configuration.

Five variables the backend reads are deliberately **not** options, because a UI
field for them would be a footgun: `HA_WS_URL`, `HA_BASE_URL`, `HA_ACCESS_TOKEN`
(the dev-host HA connection — under the Supervisor the token is the
Supervisor-injected `SUPERVISOR_TOKEN` instead), `SUPERVISOR_TOKEN`, and
`SONDUIT_STATIC_DIR` (dev-host SPA override). They sit on a pinned dev-only
allowlist; `backend/tests/test_app_packaging.py` fails if a backend env read
becomes neither an option nor an allowlist entry (intent D6).

### The table

Values are `app/config.yaml`'s defaults; "first install" is what to type for the
MVP trial on your own instance.

| Option | Default | Recommended first install | Why |
|---|---|---|---|
| `MA_BASE_URL` | `http://homeassistant:2291` | **Verify, then keep or replace** — see [4.1](#41-ma_base_url-which-address-do-i-type) | Where MA's command API lives. Wrong value = every MA call fails and the app looks broken (`ma_error`/`ma_unreachable`). |
| `MA_ACCESS_TOKEN` | `""` | **Leave empty** — use the Connect button ([4.2](#42-connecting-to-music-assistant)) | A non-blank option *overrides* the stored sign-in credential outright (invariant 18). It is the documented override for operators who prefer to manage the token by hand. |
| `MA_STREAM_BASE_URL` | `""` → `MA_BASE_URL` with port +2 | **Leave empty** unless LAN players must reach the stream server directly | MA's stream server (unauthenticated, session-token-in-URL) default. Nothing shipped composes a URL from it today; the first reader is the Status page's `stream_base_url` field, and the queue-session URLs it will feed are blocker B2's territory. Set it only when you know the derived value is wrong (e.g. a reverse proxy in front of MA). |
| `SONDUIT_DATA_DIR` | `/data` | `/data` (leave it) | SQLite location; the Supervisor mounts the app's `data:` share there, so the DB survives updates (invariant 15). |
| `SUBSONIC_USERNAME` | `""` | **Any name you like** (e.g. `sonduit`) to run 5.8–5.10 | One of the **three** that bootstrap the single Subsonic credential row — and the row is written **only when this AND `SUBSONIC_PASSWORD` are both non-blank** (`password_secret` is NOT NULL: the recoverable secret is the point, `app/main.py`'s bootstrap). Left empty, no row exists and every `/api/sync/*` call is a 401. |
| `SUBSONIC_PASSWORD` | `""` | **Any value** (it is the stored secret, not a login you type) | The other half of the row's existence condition. Password-typed option (never echoed to the log by name). |
| `SUBSONIC_API_KEYS` | `""` | **A 40-hex key** (see [4.3](#43-subsonic-and-sync-credentials)) | The credential the `/api/sync` routes and `/rest/*` accept as `Authorization: Bearer <apiKey>`. Sync clients need this one. Entries under 32 characters are skipped with a WARNING, so a row can exist with **no** working key. |
| `SONDUIT_INGRESS_ALLOWLIST` | `""` (gate off) | **`172.30.32.2,<the sync client's LAN IP>`** — see [4.4](#44-sonduit_ingress_allowlist-blocker-b1-operator-duty) | Blocker B1's operator duty: restrict ingress to the HA host plus the sync clients that call the app directly. |
| `SONDUIT_HA_PLAYBACK_EVENTS` | `"true"` | `"true"` | Gates `sonduit_playback` events (title/artist/album leave the container to HA — privacy-relevant). The smoke check in 5.7 needs it on. Telemetry counters are unaffected either way. |
| `SONDUIT_MA_PLAYLIST_MIRROR` | `"false"` | `"false"` for the base trial; `"true"` to run 5.6's mirror check | The intent's **only** MA-write surface (writes sonduit playlists into MA builtin playlists), so it is opt-in (invariant 20/30). |
| `SONDUIT_SYNC_MEDIA_PATH` | `""` | `/media` (or the subdir of the media share your library lives under) | The container path of the app's read-only `map: {type: media, path: /media}` mount. Set ⇒ the manifest carries real `size`/`sha256`; empty ⇒ it doesn't, and `?max_bytes=` is refused with `budget_unsupported` — an honest no, never a silently ignored budget. |
| `SONDUIT_MA_LOCAL_PATH` | `""` | MA's **scan root as seen inside the container**, e.g. `/media/sonduit-fork-test` | The one operator-declared input for the local-file path: `posixpath.join(SONDUIT_MA_LOCAL_PATH, mapping.item_id)` (invariant 32). Empty ⇒ nothing is eligible anywhere, which is the honest off shape, never a guessed root. |

`SONDUIT_SYNC_MEDIA_PATH` and `SONDUIT_MA_LOCAL_PATH` are two views of the **same
host share** — one through sonduit's media map, one through MA's provider — and
eligibility is only meaningful when they agree. See
[`docs/offline-sync.md`](offline-sync.md)'s manifest section for the rules.

### 4.1 `MA_BASE_URL`: which address do I type?

Two candidates, one install. Try them in this order; both checks answer in seconds
and neither needs a sonduit restart.

**Step 1 — try the shipped default.** Open **Settings → Apps → Sonduit →
Configuration** and leave `MA_BASE_URL` at `http://homeassistant:2291` (the
`backend/app/ma/config.py` default). Restart the app, open the Sonduit panel →
**Status**, and read the rows.

**Expected when it is correct:** the Status card's `Token` row shows a token
state, and pressing **Connect to Music Assistant** ([4.2](#42-connecting-to-music-assistant))
lands you on Music Assistant's **login page** — an HTML page with MA's own
sign-in form, not a browser error page.

**If instead you get** `ma_unavailable` on the Status page, a
`Could not load the Music Assistant status` error, or the Connect button dies with
a connection error (`ERR_CONNECTION_REFUSED` / `ERR_EMPTY_RESPONSE` after a wait),
the default does not resolve on your instance. That is the expected outcome on a
plain MA **add-on** install — `homeassistant:2291` is the address MA's *app* mode
serves on, and an add-on serves its webserver on 8095.

**Step 2 — use the live-verified alternative.** Set

```
MA_BASE_URL = http://d5369777_music_assistant:8095
```

Save, restart the app, re-open **Status**, and repeat the Connect check.

**Expected when it is correct:** MA's login page. `d5369777_music_assistant` is the
add-on's container name on the HA network (`<repository-id>_music_assistant`, the
same 8-char-hash rule as an app source ID) and `:8095` its webserver — that exact
value is what the B3 amendment observed live
([amendment §5](../.agent/reports/pr53-b3-fork-a-amendment-proposal.md):
"Add-on `d5369777_music_assistant` 2.10.13 … webserver `http://192.168.1.12:8095`,
JSON-RPC `POST /api`") and intent **F9** names it as the alternative to confirm
per-instance. **Your suffix will differ** — the container name is per-install.
Find it: **Settings → Apps → Music Assistant**, or the supervisor log line when MA
starts; `172.30.32.x`-style addresses also work if you prefer an IP.

Which one is right for you: **the value that produced MA's login page is the one
to keep** — leave `MA_BASE_URL` set to exactly that. Also read the Status page's
`Stream base URL` row: it should be the same host with the port **+ 2**
(`:8095` → `:8097`). If it shows `—`, your `MA_BASE_URL` has no port and the
port+2 default cannot be derived.

### 4.2 Connecting to Music Assistant

Primary path (the U05 flow, documented in
[`docs/ma-auth.md`](ma-auth.md)): on the **Status** page press **Connect to
Music Assistant**. The browser goes to `{MA_BASE_URL}/login?return_url=…&device_name=sonduit`,
you sign in **at Music Assistant** (sonduit never sees the password), MA sends the
browser back with a session token, sonduit exchanges it for a long-lived token of
its own via MA's `auth/token/create`, stores it in the app database, and drops the
browser back on the panel.

**Expected:** back on **Status**, the row reads **Connected** and
`Token: present (signin)`. Confirm out-of-band in MA's own UI: **Settings →
Profile → Long-lived access tokens** lists a token named `sonduit` beside your
own. That's the observable that the mint really happened; MA shows the token value
only at creation, and sonduit never returns it from any GET.

Sanity-check it through the API (bare path, from the HA host or any peer the
allowlist admits — see 4.4):

```sh
curl -s http://<app-host>:8099/api/ma/status
```

**Expected:** `{"token_present":true,"token_source":"signin","base_url":"<what you set>","stream_base_url":"<base port+2>","needs_reauth":false}`
— the shape byte-pinned by `backend/tests/test_ma_status_api.py`. `token_source`
is the field that tells you which of the two doors you came through:
`"option"` (you set `MA_ACCESS_TOKEN`) or `"signin"` (you used the button).

Override path (equivalent, no browser): create a long-lived token in MA's own UI
(**Settings → Profile → Long-lived access tokens**), paste it into the
`MA_ACCESS_TOKEN` option, save, restart the app. Status then reads
`Token: present (option)`. The option wins over a stored sign-in row whenever it
is non-blank; `POST /api/ma/auth/disconnect` (the **Disconnect** button) clears
only the stored row. Revoking either token is a manual MA **Settings → Profile**
step — sonduit does not persist a token id, so it cannot revoke on your behalf.

If a sign-in fails, the browser lands back on the panel with `?ma_auth=error` and
any previously stored credential is left untouched — a broken MA never logs you
out.

### 4.3 Subsonic and sync credentials

To exercise the sync/`/rest` legs (5.8–5.10) you need **all three** `SUBSONIC_*`
options set, not just the key. The credential row that authenticates
`/api/sync/*` is bootstrapped at startup **only when `SUBSONIC_USERNAME` and
`SUBSONIC_PASSWORD` are both non-blank** (`password_secret` is NOT NULL — the
recoverable secret is the point); `SUBSONIC_API_KEYS` alone creates nothing, and
the only clue is a `subsonic credential bootstrap skipped: SUBSONIC_USERNAME and
SUBSONIC_PASSWORD must both be set` WARNING in the app's Log tab. The username and
password are yours to pick — they are stored credentials, not a login you type
here — but they must be non-empty:

| Option | Set to |
|---|---|
| `SUBSONIC_USERNAME` | any name, e.g. `sonduit` |
| `SUBSONIC_PASSWORD` | any value |
| `SUBSONIC_API_KEYS` | a 40-hex key — any 40 hex digits you generate yourself |

```sh
openssl rand -hex 20
```

Entries shorter than 32 characters are dropped with a WARNING, so use the full
40 hex characters the command above produces. Save, restart the app, then:

```sh
curl -s -H "Authorization: Bearer <that-key>" http://<app-host>:8099/api/sync/ping
```

**Expected:** `{"ok":true,"user_id":"default"}` — the route answers as the
credential row's user (blocker-independent, invariant 33: header identity is
never consulted on `/api/sync`).

If you get the 401 instead, check which of the two causes it is: a missing/blank
username **or** password means the row was never created (read the Log tab for
the `bootstrap skipped` WARNING), while a wrong or short key means the row exists
but your bearer value is not among its keys. Both answer the one 401 body, so a
probe can't tell the arms apart:
`{"error":{"type":"sync_unauthorized","detail":"Valid sync credentials are required"}}`.

Prefer Bearer over `Authorization: Basic` — Basic carries the password
base64-encoded (encoding, not encryption) across the LAN hop.

### 4.4 `SONDUIT_INGRESS_ALLOWLIST` (blocker B1 operator duty)

Set it to the HA host plus every client that dials the app directly:

```
172.30.32.2,192.168.1.50
```

- `172.30.32.2` is the HA host as seen from the container (the Supervisor on the
  app network) — the only peer the HA app security docs allow an ingress app to
  accept. Without it in the list you could not use the panel at all.
- `192.168.1.50` is a placeholder for **your sync client's exact LAN IP** — the
  phone/car unit/`curl` host from 4.3 that calls `/api/sync/*` directly. It is a
  foreign peer under the single-IP gate, so it must be named.
- **Comma-separated, one exact IP per entry, no CIDR and no subnet matching**
  (D7 rejects ranges). Entries are trimmed; empty entries dropped.
- The gate is **off** (and the container log carries an `ERROR`) if the option is
  empty or **any** entry fails to parse — a typo'd entry leaves the gate fully
  off rather than half-active and quietly denying the peer you meant to admit.
  Read the app's Log tab after saving: `SONDUIT_INGRESS_ALLOWLIST entry '…' is
  not an IP address; ingress gate stays OFF`.
- In-container loopback is always allowed (the image `HEALTHCHECK` needs it).
- B1's own record: an empty option reopens B1. The gate is `app/ingress_guard.py`
  registered outermost, so a foreign peer is a bare `403` before any routing,
  auth, or protocol handling.

**Expected once set:** the panel works, the sync client's `/api/sync/*` requests
get `401`/`200` (the credential gate speaking), and some third host that is not
listed gets `403`:

```sh
curl -s -o /dev/null -w '%{http_code}\n' http://<app-host>:8099/api/health   # from an unlisted host
```

---

## 5. Smoke checklist

Twelve checks. Run them in this order — the first three are the ones that tell
you whether the rest is worth running. Each is a concrete action plus the result
that makes it pass. `<app-host>` is the container's address on your LAN (the
Supervisor exposes port 8099; read it from the app's page or use the HA host's
address with the ingress route instead).

### 5.1 The panel loads under ingress (invariant 14)

**Do:** Settings → Apps → Sonduit → open the panel; then open the Library section
and the Listening stats section.

**Expected:** the SPA renders — drawer with Library / Listening stats / Status,
the three-pane table, the app-bar search — and its data panes populate. All its
calls go through the ingress prefix (`X-Ingress-Path`), which the middleware
strips before routing, so no path configuration is involved on either side.

### 5.2 `/api/health`

```sh
curl -s http://<app-host>:8099/api/health
```

**Expected:** `{"status":"ok","db":"ok"}`. `db` is the DB ping; anything other
than `ok` means `SONDUIT_DATA_DIR` is not writable and nothing else will work —
check the `data:` share mount in the app's Log tab. The same URL is the
Supervisor watchdog target (`watchdog: http://[HOST]:[PORT:8099]/api/health`), so
the Supervisor is calling it every 30 s whether or not you do.

### 5.3 The Status page shows connected

**Do:** open the Sonduit panel → **Status**.

**Expected:** `Token: present (option)` or `present (signin)`; `Base URL` equals
the `MA_BASE_URL` you kept from [4.1](#41-ma_base_url-which-address-do-i-type);
`Stream base URL` is that host with the port +2 (not `—`); no warning banner. If
`needs_reauth` is true, MA is refusing the stored sign-in token — press Connect
again. This page exists precisely so a tokenless install is not an opaque
`ma_error`, and it makes no MA call, so it still answers when MA is down.

### 5.4 Browse the library

**Do:** drawer → **Library**; then the drawer's provider tree — expand a provider
and click into it, then use the breadcrumb's `..` to come back up.

**Expected:** tracks list with titles; paging works (200-row pages); expanding a
provider fetches that provider's top level (no `path` query = MA's default
`{provider}://`), and the breadcrumb goes up one level per click. If a provider
that should be there is missing, press the refresh button in the drawer's
provider tree (`POST /api/providers/refresh`) — scope reconciles with MA's active
providers at startup and on that call, and a failed startup reconcile only logs a
WARNING (an unreachable MA must never block app start).

### 5.5 Create a playlist

**Do:** drawer → **Playlists** → create a playlist, give it a name, add tracks
from the library table's context menu. Then reload the page.

**Expected:** `201`-style success (the row appears), the playlist survives a
reload, and adding a duplicate member does not double it. Bad name → `422` with a
structured error; the detail page 404s for an id you do not own.

### 5.6 Smart playlist materializes (and mirrors, if opted in)

**Do:** create a playlist with **rules** (the rule editor: pick fields, operators,
values) and open it.

**Expected:** the item list is the compiled rule's answer — non-empty, and it
changes when you edit a rule row. Then, if you set
`SONDUIT_MA_PLAYLIST_MIRROR: "true"` and restarted: in the **HA media browser**
under the Music Assistant source, a playlist named
`sonduit · <your name> · #<id>` appears, and it plays. That's the live
confirmation of the mirror's MA writes (the checklist in
[`docs/ha-bridge.md`](ha-bridge.md) has the full mirror/reconciliation set,
including the rename-orphan limit). While the option is off, expect **zero**
`music/playlists/*` writes in MA's log.

### 5.7 Play to a MA player, with events on

**Do:** confirm `SONDUIT_HA_PLAYBACK_EVENTS` is `"true"`; pick a MA player in the
player picker and play a playlist. Then open **Settings → System →
Developer tools → Events → Listen to events** and type `sonduit_playback` in the
event type filter.

**Expected:** while the track plays and when you skip it, a `sonduit_playback`
event arrives per transition, carrying `kind` (`play`/`skip`), `entity_id`,
`provider`, `provider_item_id`, `track_id`, plus `title`/`artist`/`album` when
known. Events fire only for transitions observed while the app is running, and
after an app restart while something is playing you may see one re-announced
`play` — key on `time_fired`. Then set the option to `"false"`, restart, and
confirm no further events fire while the Listening stats counters keep
advancing (the two paths are independent).

No event at all, but playback works: the app is not connected to HA's event bus —
read the Log tab. A `sonduit_command` you fire from Developer tools that gets **no**
`sonduit_command_result` back within a second means the same thing (the bridge is
event-bus only, so a dead listener never receives commands and can't answer with
an error).

### 5.8 B3 residual two-curl check

This is the residual operator smoke left open when blocker B3 closed
(`.agent/blockers.md`, B3's closure record: "re-run the two-curl check against the
real library once MA holds it; confirm the real scan root is under `/media`").
It answers the two questions the synthetic
test library could not: does a **real** track mapping still look like the pinned
wire shape, and is your real scan root under `/media`.

Prereqs, in order:

1. **MA holds your real library** (a `filesystem_local` provider has scanned it)
   and you know its scan root as sonduit's container sees it.
2. **A long-lived access token belonging to the MA account that owns that
   library.** These two calls go to **MA**, not to sonduit, so MA answers as
   whoever the token belongs to — and the library you are checking is the one the
   **admin** account you onboarded MA with can browse. Create it in MA's own UI:
   **Settings → Profile → Long-lived access tokens**, on that account.
   *This is deliberately not `MA_ACCESS_TOKEN` and not §4.2's Connect-button
   token.* The token that button mints is stored in sonduit's database and is
   **never returned by any GET** (`GET /api/ma/auth/credential` reports
   `connected`/`created_at` only), so there is nothing to read out of the app
   even when the option is set by hand; and it may belong to a different MA user
   than the one holding the library. A token for the wrong account can answer
   curl 1 with a refusal or an empty browse — which per §1 you would read as
   "MA changed under the pinned facts" and act on. Do not: verify the identity
   first.
3. Set the two shell variables the curls below use (same convention as
   `<app-host>` in §5):

   ```sh
   MA=http://<ma-host>:8095          # MA's webserver, e.g. http://192.168.1.12:8095
   MA_TOKEN=<long-lived token from step 2>
   ```

**Curl 1 — the track mapping's wire shape.** Pick any local track URI (MA's UI
shows `library://track/<n>` style URIs; the command API's
`music/browse`/`music/search` give them too):

```sh
curl -s -X POST "$MA/api" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $MA_TOKEN" \
  -d '{"message_id":"1","command":"music/item_by_uri","args":{"uri":"library://track/1"}}' \
  | jq '.provider_mappings[] | select(.provider_domain=="filesystem_local") | {item_id, provider_instance, available, url}'
```

**Expected — and this is the whole point of the check:** `url` is **`null`**, and
`item_id` is a **relative** path (`Artist/Album/01-Track.mp3`) — not absolute, not
starting with `/media`, not a URL. If you see a top-level `url` on the item or a
**non-null path-like** `url` on the track mapping, MA has changed under the pinned
facts: stop, and re-run §1's fact-refresh procedure. (Amendment facts E1/E2,
verified on the 2.10.13 add-on: `music/item_by_uri library://track/1` →
mapping `"url": null`, `"item_id": "SonduitTest/ForkTest/0Alpha.mp3"`.)

**Curl 2 — the scan root is operator knowledge, not API output.** Confirm the
root is genuinely not observable, which is why the `SONDUIT_MA_LOCAL_PATH` option
exists:

```sh
curl -s -X POST "$MA/api" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer $MA_TOKEN" \
  -d '{"message_id":"1","command":"config/providers/get","args":{"instance_id":"<filesystem_local instance id>"}}' \
  | jq '{has_setup_data: (has("setup_data")), values_has_path: (.values // {} | has("path"))}'
```

**Expected:** `{"has_setup_data": false, "values_has_path": false}` — the payload
keys are `[default_name, domain, enabled, instance_id, last_error, name, status,
type, values]` and `values` carries no `path`. (Amendment fact E3. The instance id
to substitute is the provider's `filesystem_local--<suffix>` identifier — the
amendment's own provider was `filesystem_local--TAhKhRA2` — shown in MA's provider
settings and listed by the `providers` command, the one sonduit itself uses.) Its
companion probe: asking MA for the value directly errors —
`config/providers/get_value` with `key=path` fails, which is the pure-API
variant of "the root is not obtainable" and the reason option (a) had to become
(a′) declared-root.

**Then the sonduit-side half** — set `SONDUIT_MA_LOCAL_PATH` to the real scan root
as **sonduit's container** sees it (for an MA add-on that scanned the media share,
that's the same host directory under `/media`, e.g. `/media/music`):

```sh
curl -s -H "Authorization: Bearer <40-hex key>" \
  "http://<app-host>:8099/api/sync/manifest?playlist_id=<id>" \
  | jq '[.items[] | select(.sync) | {track_id, path_token}]'
```

**Expected:** each syncable member carries a `path_token` that is
`join(SONDUIT_MA_LOCAL_PATH, item_id)` and **sits under `/media`** — i.e. the
composed path starts with `/media/`. A member whose composition lands outside the
share comes back `sync: false` with `reason: "not_media_served"`; that is the
confirmation that "the real scan root is under `/media`" is *not* satisfied, and
the fix is to re-scan the MA provider inside the share HA serves (see
[`docs/offline-sync.md`](offline-sync.md)'s reason table). Nothing eligible at all
with `reason: null` everywhere usually means the option is empty or absolute-but-
wrong.

### 5.9 Sync manifest endpoint spot-check

```sh
curl -s -H "Authorization: Bearer <40-hex key>" \
  "http://<app-host>:8099/api/sync/manifest?playlist_id=<id>" | jq '{playlist_id, version, total_bytes, selected_bytes, n: (.items|length)}'
```

**Expected:** `200`; `version` is a 40-hex sha1; `total_bytes`/`selected_bytes`
are numbers **only when `SONDUIT_SYNC_MEDIA_PATH` is set** (mapped mode) and the
items carry real `size`/`sha256`; `n` equals the playlist's member count. Two more
arms worth checking while you're here:

- Same request with `&since_version=<the version you just got>` → `"items": null`
  (nothing changed — keep your copy). Branch on `items`, not on `changed`.
- `&max_bytes=1000` with the media map **not** set → `400
  {"error":{"type":"budget_unsupported"}}`. An honest no.
- No credentials at all → `401` with the single `sync_unauthorized` body.

Then one download leg:

```sh
curl -s -o /dev/null -D - -H "Authorization: Bearer <40-hex key>" \
  "http://<app-host>:8099/api/sync/file/<track_id>" | head -5
```

**Expected:** `302` with a `location:` that is **HA's signed `/media` URL, carried
verbatim** — sonduit appends nothing to it. From the sync client's own network,
that host must be reachable (HA's advertised address, not `localhost`); that
reachability is exactly the part tests cannot see. Do **not** re-call this route
mid-download to "refresh" the link — each call can mint a fresh signed URL.

### 5.10 Stats rows appear

**Do:** play something (5.7), then open the panel → **Listening stats**. Or by API:

```sh
curl -s "http://<app-host>:8099/api/stats/summary?days=30" -H 'X-Remote-User-Id: default'
curl -s "http://<app-host>:8099/api/stats/history?limit=5"            -H 'X-Remote-User-Id: default'
```

**Expected:** `summary` answers `window_days`, `plays`, `skips` and the three
top-lists; `history` returns the plays you just made, most recent first. Both are
read-only and MA-silent (no MA call, no writes). Counters advance even with
`SONDUIT_HA_PLAYBACK_EVENTS: "false"` — those are different paths.

### 5.11 Surprise Me returns items

```sh
curl -s "http://<app-host>:8099/api/library/surprise?limit=10&seed=13" -H 'X-Remote-User-Id: default' \
  | jq '{n: (.items|length), seed, first: .items[0] | {title, score}}'
```

**Expected:** `n` = 10 (fewer only if the corpus is smaller), `seed` echoes `13`,
each item carries a `title` and a numeric `score` that can be **negative** (the
raw affinity — the floor applies to the sampling weight, not the wire value).
Re-send the same `seed` and get the identical list; drop the `seed` and get a
different one. Tracks you just played in the last 7 days are excluded from the
draw — so the list should *not* simply be your recent plays.

### 5.12 whoami shows the ingress user

**Do (through the panel, which is the point):** open the Sonduit panel and read
the identity chip in the app bar (it renders `GET /api/whoami`: the display name
when the proxy supplied one, else the user id). Cross-check the route itself:

```sh
curl -s http://<app-host>:8099/api/whoami -H 'X-Remote-User-Id: 01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13' -H 'X-Remote-User-Display-Name: Marlene'
```

**Expected:** `{"user_id":"01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13","display_name":"Marlene","is_default":false}`.
Through the **panel**, HA's proxy injects those headers and you see *your* HA
user's id and display name, with `is_default: false` for **any** named
proxy-supplied id — the field is `user_id == DEFAULT_USER_ID`
(`app/api/whoami.py`), so it goes false on the very first request from a signed-in
user and says nothing about whether anyone else has playlists. `true` only when no
`X-Remote-User-Id` arrives at all. The point of the check is that the SPA never
sets an identity header itself (invariant 25): a whoami showing the browser's
value instead of the proxy's would mean the trust model is broken.

---

## 6. Upgrade path

A release is three coordinated human actions on the distribution-duties issue
(#79) plus one click in the store. The three version sources — `app/config.yaml`
`version`, the pushed git tag, and the image's `io.hass.version` label — are
enforced to be one value, so do them in this order:

1. **Bump `version:` in `app/config.yaml`** to the next `X.Y.Z`, in a PR
   (the "config version bump PR"). This is the single source of truth for the
   image tag; nothing else may invent a version.
2. **Tag it** `vX.Y.Z` — gitflow ruling on #79: cut `release/vX.Y.Z` from
   `develop`, merge to `main` and back to `develop`, and tag `vX.Y.Z` on the
   `main` merge commit. The tag push is what triggers the build; a branch push
   builds nothing.
3. **Watch the build:** `gh run list --repo jptrsn/sonduit --workflow build-image.yaml`
   → `Build image` **success**, `prepare` → *Version guard* printing
   `Tag vX.Y.Z matches the app/config.yaml version X.Y.Z`. If the guard failed,
   the tag and `app/config.yaml` disagree — fix the version, don't retag blindly.
   (A `workflow_dispatch` run republishes the current config version with no new
   tag — that's U03's own acceptance check.)
4. **Update via the app store:** Settings → Apps → Sonduit → **⋮ → Check for
   updates** → **Update**. The Supervisor pulls the new tag, then restarts the app.

**Expected:** the app's page shows the new version, the panel opens, and
`GET /api/health` answers `{"status":"ok","db":"ok"}`. Your options survive the
update (they live in the Supervisor's app config, not the image) and your DB
survives it (it is on the `data:` share, invariant 15). Schema migrations run at
startup, so the first start after an update may take a moment longer.

Rollback: the Supervisor keeps the previous app version available (⋮ → **Reinstall**
after changing the channel is the blunt route; the safe one is to tag the previous
version and let the store offer it). Because migrations are forward-only in this
repo, roll back **before** exercising new features if you must go back.

---

## NOT VERIFIED by the test suite

This repo's verification policy is **tests-only**: behaviour is observed through
pytest + TestClient + mocked MA/HA, and container builds plus live HA/MA smoke are
**manual (human) work** (policy note 2026-10-12). Nothing below has been executed.
Execute them as part of the MVP trial and record results on the
distribution-duties issue **#79** — never mark one done from a green test run.

- [ ] **This whole runbook, end to end, on the operator's HAOS instance** — that
      *is* the MVP trial (#79). Add-repo → install → options → Connect sign-in →
      the twelve smoke checks in §5.
- [ ] **§2's gates on a real repo/package state** — the `gh`/`docker pull` commands
      are documented from GitHub's package-visibility behaviour (intent F10) and
      the workflow's own guard text, not from a run.
- [ ] **§4.1's MA_BASE_URL decision on a live instance** — `http://homeassistant:2291`
      is `backend/app/ma/config.py`'s default and
      `http://d5369777_music_assistant:8095` is what the B3 amendment observed on
      its instance (intent **F9**); which one answers on *yours* is unexercised,
      and the container-name suffix is per-install.
- [ ] **The MA sign-in round trip**: that the browser really lands on MA's login
      page, that the token minted by `auth/token/create` appears in MA
      **Settings → Profile**, and that its identity is the user who signed in.
      (`docs/ma-auth.md` lists the same as its own NOT VERIFIED tail.)
- [ ] **§5.8's two curls against the real library** — B3's residual operator smoke:
      only the two synthetic files under `/media/sonduit-fork-test` were ever
      observed, so real filenames, multi-disc layouts and CUE sheets are untested.
      Also unverified: HA actually *serving* the composed path to a player
      (`/media` `LocalMediaView` fetch + `Range` resume).
- [ ] **`docker build` / `docker compose up`** of `app/Dockerfile` and the compose
      file — manual (human) work under the same policy (see also
      `.agent/reports/container-verification-report.md`).
- [ ] **The live HA/MA smoke checklists that predate this doc**: the HA-bridge
      command/mirror/reconciliation set in
      [`docs/ha-bridge.md`](ha-bridge.md), and the media-map mount, signed-URL
      issuance + Range resume, LAN reach of the signed host, ingress widening and
      offline replay in [`docs/offline-sync.md`](offline-sync.md).
- [ ] **The MA version hold** — the installed MA add-on version on the trial box
      is the operator's to read and report (#79's duty); this repo pins facts at
      2.10.13 and cannot assert what is installed today.
