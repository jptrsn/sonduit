# Music Assistant authentication: why sonduit needs a token

Documentation for the question that keeps coming back in support threads —
*"sonduit is a Home Assistant app, and the Music Assistant integration needs no
login, so why does sonduit still need `MA_ACCESS_TOKEN`?"* The short answer is
**yes, it does**: MA's app-mode no-login is not a trust relationship between
apps and MA, it is a token handoff that only Home Assistant Core can receive.
This page records the verified facts and their primary sources so the question
does not have to be re-litigated, plus the two ways to give sonduit a token.

What sonduit will actually use right now is visible without reading any of
this: open the **Status** page in the app (the drawer item), or call the route
behind it.

```
GET /api/ma/status HTTP/1.1
```

```json
{
  "token_present": false,
  "token_source": "none",
  "base_url": "http://homeassistant:2291",
  "stream_base_url": "http://homeassistant:2293"
}
```

`token_present` is whether a non-blank `MA_ACCESS_TOKEN` reached the process
after the app-options bridge; `token_source` names where it came from
(`"option"`, `"none"`, and — after the sign-in flow lands — `"signin"`);
`base_url`/`stream_base_url` are the effective `MAConfig` values, with
`stream_base_url` `null` when it cannot be derived. The token **value** is
never in this response, and the route makes **no** MA call, so it still answers
when MA is down — which is exactly the state you are diagnosing. With a token
configured:

```json
{
  "token_present": true,
  "token_source": "option",
  "base_url": "http://homeassistant:2291",
  "stream_base_url": "http://homeassistant:2293"
}
```

Both bodies above are pinned byte-for-byte against the real route by
`backend/tests/test_ma_status_api.py`'s sibling docs pin
(`backend/tests/test_ma_status_docs_auth.py`) — editing a shape without editing
this page fails.

## The belief, and what is actually true

The claim "an app doesn't need the token" is **half-true**. There is a real
mechanism behind it — Music Assistant does hand a token to Home Assistant, and
the HA integration then talks to MA with no login prompt — but every step of
that mechanism is closed to a third-party app. Six facts, each checked against
primary sources on 2026-12-03.

### F1 — MA announces itself to the Supervisor, carrying a token

`music-assistant/server` 2.10.13
`music_assistant/controllers/discovery/controller.py`
(`_announce_to_homeassistant`) POSTs to `http://supervisor/discovery` with:

```python
{"service": "music_assistant",
 "config": {"host": os.environ["HOSTNAME"], "port": INGRESS_SERVER_PORT,
            "auth_token": <homeassistant system user token>}}
```

`INGRESS_SERVER_PORT` is 8094 (`music_assistant/constants.py`) and the
announcement repeats every `HA_ANNOUNCE_INTERVAL = 86400` s. So the token does
travel — from MA **to the Supervisor**, on MA's own initiative.

### F2 — Reading that announcement is restricted to Home Assistant Core

`home-assistant/supervisor` 2026.11.0 `supervisor/api/discovery.py` decorates
`list_discovery` with `@require_home_assistant`, and
`supervisor/api/utils.py`'s `require_home_assistant` raises `HTTPUnauthorized`
unless the request originates from the Home Assistant container:

```python
if request[REQUEST_FROM] != coresys.homeassistant:
    raise HTTPUnauthorized
```

There is also no bus event: `supervisor/discovery/__init__.py` only pushes the
discovery to HA, so nothing *notifies* an app that a token became available. An
app cannot read the handoff — not "shouldn't", but `401`-refused. (This is why
sonduit's manifest deliberately does **not** ask for `hassio_api`: there would
be nothing on that API for it to use that HA already got.)

### F3 — The token never leaves Home Assistant Core

HA Core 2026.11.3 `homeassistant/components/music_assistant/config_flow.py`
stores the discovered token in the config entry's `data`, and
`homeassistant/config_entries.py`'s `as_json_fragment` — the projection used by
both the websocket `config_entries/get` command and the REST config-entry
views — omits `data` entirely. Even an app with `homeassistant_api: true`
(sonduit does) that queried HA's own config-entry API would see the entry
*without* its credentials.

### F4 — The token is Bearer-only and bound to MA's ingress site

MA 2.10.13 `music_assistant/controllers/webserver/helpers/auth_middleware.py`
(`get_authenticated_user`) authenticates `Authorization: Bearer …` via
`authenticate_with_token` (MA's own JWT/legacy path) and then explicitly
**rejects the `homeassistant_system` user on the regular webserver**:

```python
if not is_request_from_ingress(request) and user.username == HOMEASSISTANT_SYSTEM_USER:
    return None
```

That user (`get_homeassistant_system_user`, role SERVICE,
`controllers/webserver/auth.py`) is accepted only on the internal ingress site
(`is_request_from_ingress`, port 8094), and the `X-Remote-User-*` trust path
additionally requires the peer to be `HASSIO_SUPERVISOR_IP = 172.30.32.2`. A
sonduit container is neither the Supervisor nor MA's ingress client, so even a
stolen system token would not authenticate it.

### F5 — MA documents the token requirement for its API

The music-assistant.io [API page](https://www.music-assistant.io/api/): *"Every
request needs an authentication token. Create a long lived access token in the
MA UI via **Settings → Profile**"* and send it as `Authorization: Bearer
<token>`. The same site's "Installing the HA Integration" notes that the
integration asks you to log in *when MA does not run as a Home Assistant App* —
i.e. the no-login experience is precisely the F1/F2/F3 Supervisor handoff, not a
general "apps are trusted" rule.

### F6 — The self-service path is MA's own login flow

HA Core's `async_step_auth` redirects the browser to
`{ma_url}/login?return_url=…&device_name=…`, and `async_step_finish_auth`
exchanges the returned session token with `create_long_lived_token`
(`music-assistant/client` 1.8.1 `music_assistant_client/auth_helpers.py`), which
calls the websocket command `auth/token/create`
(`music_assistant_client/auth.py:26-40`: `name` required, `user_id` admin-only —
any authenticated user may mint their own token). That is the flow the in-app
**Connect to Music Assistant** button implements, and it is the only
self-service route that exists for an app.

## The conclusion

**Apps need a token. The HA-integration no-login is not available to apps.**

MA's tokenless HA experience is the Supervisor discovery handoff: MA pushes a
token to the Supervisor (F1), only the HA Core container may read it (F2), HA
Core keeps it out of every projection an app could query (F3), and the token
itself only authenticates on MA's internal ingress site from the Supervisor's
own IP (F4). None of those doors open for a third-party app, and MA's own API
documentation states the token requirement outright (F5).

So a tokenless sonduit is not "trusted but lazy" — it is unauthenticated. Every
MA command is refused, and because MA's refusals arrive as ordinary API errors,
they surface on sonduit's surfaces as the generic `ma_error`
([`docs/ha-bridge.md`](ha-bridge.md)'s troubleshooting taxonomy). The
**Status** page exists so you see that before you file it as a bug.

## Two ways to give sonduit a token

sonduit resolves its MA credential in this order: the `MA_ACCESS_TOKEN` option
→ (once the sign-in flow lands) the stored sign-in credential → none.

### 1. The option — available today

Home Assistant **Settings → System → Music Assistant** (the app, not the
integration) → **Configuration** → `MA_ACCESS_TOKEN`, paste the token, restart
the app. The Supervisor writes the configured options to `/data/options.json`
and sonduit's own entrypoint applies every non-blank option as the environment
variable of the same name before uvicorn starts
([`backend/app/ha_options.py`](../backend/app/ha_options.py)), which is why the
app needs no restart of HA itself — just of the app.

To create the token: open Music Assistant's own UI → **Settings → Profile** →
**Long-lived access tokens** → create one, and copy it *once* (MA shows it
only at creation).

Notes worth knowing:

- **Keep it private.** It is a bearer credential for your MA server; anything
  that has it can act as you there. It is a `password`-typed option, never
  logged by name-only logging, and never returned by any sonduit endpoint.
- It does **not** expire on its own schedule that sonduit pre-empts: when MA
  rejects it, that is an `ma_error`/auth failure, and the Status page's warning
  is the re-entry point. Revoking it is a manual MA **Settings → Profile** step
  (sonduit does not persist a token id, so it cannot revoke on your behalf).
- `MA_BASE_URL` (default `http://homeassistant:2291`) and
  `MA_STREAM_BASE_URL` (default: `MA_BASE_URL` with its port + 2) are options
  too — see the Status page for what this install resolved.

### 2. In-app sign-in — after U05

Once the sign-in flow (app-distribution unit 05) is available, the Status
page's warning is replaced by a **Connect to Music Assistant** button: it
performs exactly F6's flow — your browser signs in at MA, sonduit exchanges the
returned session token for its own long-lived token via `auth/token/create`,
and stores it in the app database. No copying tokens out of MA's profile page.

**The option always wins.** A configured `MA_ACCESS_TOKEN` overrides the stored
credential, so an operator who prefers to manage the token explicitly can keep
doing so and the sign-in flow stays unused.

## Troubleshooting from the Status page

| Status page says | Meaning | What to do |
|---|---|---|
| `Music Assistant is not connected — set MA_ACCESS_TOKEN …` | No token reached the process: the option is empty/blank, or it was set without restarting the app | Set the option (above) and restart the app; re-open Status |
| `Token: present (option)` but commands still fail with `ma_error` | The token exists but MA refuses it — revoked, wrong MA server, or copied incompletely | Create a fresh long-lived token in MA → Settings → Profile; check `base_url` on this page points at the MA you mean; MA's own logs have the reason |
| `ma_unavailable` / `Could not load the Music Assistant status` | Not an auth problem — MA is unreachable at `base_url` (the status route itself answers regardless, so this line means the *app* is unreachable) | Is the app running? Is MA running? `MA_BASE_URL` correct? See [`docs/ha-bridge.md`](ha-bridge.md)'s `ma_unreachable` row |
| `Stream base URL: —` | No port in `MA_BASE_URL`, so the port+2 default cannot be derived | Set `MA_STREAM_BASE_URL` explicitly if you use queue-session audio |

## NOT VERIFIED by the test suite

The test suite pins the route's shape, both token arms, the config resolution,
the absence of any MA call, the SPA's warning arm and both ingress shapes
(`backend/tests/test_ma_status_api.py`,
`backend/tests/test_ma_status_docs_auth.py`,
`frontend/src/views/StatusView.test.tsx`, `frontend/src/lib/api.test.ts`,
`frontend/e2e/ma-status.spec.ts`). The following stay **manual (human)** checks
under this repo's tests-only device policy:

- Rendering inside a real HA ingress panel (U06's install smoke).
- A live MA round trip: that a token created in MA's profile page actually
  authenticates, and that a revoked one produces the auth failure this page
  claims (the client/MA behaviour is cited from source, not exercised).
- The docs link resolving from inside the HA panel (it points at the GitHub
  blob for this file, since the runtime image ships only `backend/` plus the
  built SPA — `docs/` is not in the image).
