"""Sonduit FastAPI application factory and Ingress path handling."""

import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from app.api.health import router as health_router
from app.api.ma import register_ma_error_handlers
from app.api.ma import router as ma_router
from app.api.ma_status import router as ma_status_router
from app.api.playback import register_playback_error_handlers
from app.api.playback import router as playback_router
from app.api.playlists import register_playlist_error_handlers
from app.api.playlists import router as playlists_router
from app.api.providers import register_scope_error_handlers
from app.api.providers import router as providers_router
from app.api.stats import router as stats_router
from app.api.surprise import router as surprise_router
from app.api.telemetry import router as telemetry_router
from app.api.tracks import register_track_error_handlers
from app.api.tracks import router as tracks_router
from app.api.whoami import router as whoami_router
from app.db.database import Database, resolve_db_path
from app.db.subsonic_credentials import upsert_bootstrap
from app.db.users import DEFAULT_USER_ID
from app.ha.bridge import HaBridge
from app.ha.config import HAConfig
from app.ha.events import COMMAND_EVENT, PLAYBACK_EVENT
from app.ha.listener import HAEventListener
from app.ingress_guard import peer_allowed, resolve_allow_ips
from app.ma.client import MAError, MusicAssistantClient
from app.ma.config import MAConfig
from app.ma.credentials import MaAuthState, apply_ma_token
from app.ma_auth import install_access_log_redaction
from app.ma_auth import router as ma_auth_router
from app.media_source.mirror import MirrorCoordinator
from app.providers import scope
from app.subsonic.router import include_subsonic, register_subsonic_error_handlers
from app.sync.api import register_sync_error_handlers
from app.sync.api import router as sync_router
from app.sync.file_meta import sync_media_path
from app.telemetry.pipeline import TelemetryPipeline
from app.telemetry.sessions import Transition

INGRESS_PATH_HEADER = "X-Ingress-Path"

STATIC_DIR = Path(__file__).parent / "static"

logger = logging.getLogger(__name__)


def normalize_ingress_path(raw: str) -> str:
    """Normalize the X-Ingress-Path header to a bare prefix ("" means root)."""
    path = raw.strip()
    if not path.startswith("/"):
        path = f"/{path}"
    return path.rstrip("/")


def resolve_static_dir() -> Path:
    """Resolve the directory the ``/`` StaticFiles mount serves (intent D2).

    Order: ``SONDUIT_STATIC_DIR`` (non-blank) → that path if it is a
    directory; else ``<repo-root>/frontend/dist`` (the built SPA) if it
    exists; else the committed ``backend/app/static`` placeholder. The repo
    root is ``Path(__file__).resolve().parents[2]`` — ``/app`` inside the
    image, where the unit-03 Dockerfile stage will copy the build to
    ``/app/frontend/dist``.
    """
    override = os.environ.get("SONDUIT_STATIC_DIR", "").strip()
    if override:
        candidate = Path(override)
        if candidate.is_dir():
            return candidate
    built = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if built.is_dir():
        return built
    return STATIC_DIR


async def _bootstrap_subsonic_credentials(database: Database) -> None:
    """Upsert the Subsonic credential row from the SUBSONIC_* env (D2/R6).

    The row is written only when SUBSONIC_USERNAME and SUBSONIC_PASSWORD
    are both non-blank (password_secret is NOT NULL — the recoverable
    secret is the point, fact 2). SUBSONIC_API_KEYS is split on ",",
    entries are stripped, and entries shorter than 32 characters are
    skipped with a warning (D2's admission rule); a row is still created
    without an api_key_hash when no key survives. Nothing here raises:
    credential bootstrap must never block app start (unit-03 criterion 6
    shape). Logs names and counts only — the password and the key hashes
    are secrets (the names-only precedent: app/ha_options.py's options log).
    """
    username = os.environ.get("SUBSONIC_USERNAME", "").strip()
    password = os.environ.get("SUBSONIC_PASSWORD", "")
    if not username or not password.strip():
        if username or password.strip():
            logger.warning(
                "subsonic credential bootstrap skipped: SUBSONIC_USERNAME and "
                "SUBSONIC_PASSWORD must both be set (the row needs the recoverable secret)"
            )
        return
    keys: list[str] = []
    for raw in os.environ.get("SUBSONIC_API_KEYS", "").split(","):
        entry = raw.strip()
        if not entry:
            continue
        if len(entry) < 32:
            logger.warning(
                "SUBSONIC_API_KEYS entry for %s is shorter than 32 characters; skipped",
                username,
            )
            continue
        keys.append(entry)
    try:
        await upsert_bootstrap(database, DEFAULT_USER_ID, username, password, keys)
    except Exception as exc:
        logger.warning("subsonic credential bootstrap failed for %s: %s", username, exc)
        return
    logger.info("subsonic credentials bootstrapped for %s (api_keys: %d)", username, len(keys))


def _playback_events_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """``SONDUIT_HA_PLAYBACK_EVENTS`` (ha-media-player-bridge unit 03, D4).

    Boolean-ish like the other app options (values "true"/"false", default
    "true"): unset/blank → on; "true"/"false" case-insensitive after strip;
    anything else → default on with one warning naming the unparseable
    value (the documented-default degradation the other options use).
    Pure over ``environ`` (default: os.environ) so tests drive it directly;
    create_app just calls it at pipeline construction.
    """
    if environ is None:
        environ = os.environ
    raw = environ.get("SONDUIT_HA_PLAYBACK_EVENTS", "")
    value = raw.strip().lower()
    if value == "false":
        return False
    if value not in ("", "true"):
        logger.warning(
            "SONDUIT_HA_PLAYBACK_EVENTS=%r is neither 'true' nor 'false'; using the default (on)",
            raw,
        )
    return True


def _playlist_mirror_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """``SONDUIT_MA_PLAYLIST_MIRROR`` (ha-media-player-bridge unit 04, D5).

    The intent's only MA-**write** surface ⇒ default **off** (invariant 20).
    Same boolean-ish parse as ``SONDUIT_HA_PLAYBACK_EVENTS`` (strip,
    case-insensitive) with the default flipped: unset/blank → off; "true" →
    on; anything else → default off with one warning naming the unparseable
    value. When off the coordinator is never constructed (zero
    ``music/playlists/*`` / ``tasks/get`` commands anywhere).
    """
    if environ is None:
        environ = os.environ
    raw = environ.get("SONDUIT_MA_PLAYLIST_MIRROR", "")
    value = raw.strip().lower()
    if value == "true":
        return True
    if value not in ("", "false"):
        logger.warning(
            "SONDUIT_MA_PLAYLIST_MIRROR=%r is neither 'true' nor 'false'; using the default (off)",
            raw,
        )
    return False


def create_app(
    db_path: str | Path | None = None,
    ma_client: MusicAssistantClient | None = None,
    ha_config: HAConfig | None = None,
    ingress_allow_ip: str | None = None,
) -> FastAPI:
    """Application factory.

    The database is opened (WAL pragmas) and migrated at startup, and closed
    at shutdown. db_path overrides the resolved location; tests point it at
    a temp file, production uses the resolved SONDUIT_DATA_DIR path.
    ma_client overrides the MA client (unit 03); production builds one from
    the MA_BASE_URL/MA_ACCESS_TOKEN environment (invariant 8).
    ha_config overrides the HA event-bus settings (unit 03, step 3);
    production resolves HAConfig.from_env() (invariant 21, D8) and tests
    point it at the mock HA WS server.
    ingress_allow_ip overrides the B1 ingress source-IP allowlist
    (app/ingress_guard.py); production reads SONDUIT_INGRESS_ALLOWLIST
    (empty = gate off — the dev/compose default; the Supervisor install
    sets the HA host IP, and D7's widening lets a comma-separated list name
    LAN sync clients beside it).
    """
    database = Database(resolve_db_path() if db_path is None else Path(db_path))
    ma = ma_client if ma_client is not None else MusicAssistantClient(MAConfig.from_env())
    ha = ha_config if ha_config is not None else HAConfig.from_env()
    # U05's credential seam: the in-process needs-reauth flag rides the one
    # client the app owns, and the resolution order (option → stored sign-in
    # credential → none) is applied to it at startup below. Attaching does not
    # clear the flag (only a successful call or a completed sign-in may).
    ma_auth = MaAuthState()
    ma.note_auth_state(ma_auth)
    # D4: MA's sign-in callback carries its session token in a query string, and
    # uvicorn's access logger records that query — redact it before anything can
    # write it to the container log.
    install_access_log_redaction()

    # Telemetry loop (unit 03): the pipeline (queue + worker) and the
    # listener are only built when a token is resolvable; otherwise the
    # /api/telemetry router still serves, with enabled: false.
    pipeline: TelemetryPipeline | None = None
    listener: HAEventListener | None = None
    bridge: HaBridge | None = None
    mirror: MirrorCoordinator | None = None
    if _playlist_mirror_enabled():
        # D5 (unit 04): the intent's only MA-write surface is built only
        # when the option is on (invariant 20) — off ⇒ no coordinator and
        # zero music/playlists/* / tasks/get commands anywhere. Independent
        # of the HA listener: playlist mutations mirror to MA even in a
        # tokenless boot (the mirror is the MA side of the feature; the
        # media-browser surfacing is MA's own, fact 13).
        mirror = MirrorCoordinator(database, ma)
    if ha.enabled:
        # Playback events (unit-03 D4): the sink is built only when the
        # option is on and a listener exists (this branch always builds
        # one; tokenless => no branch, hence no pipeline and no sink).
        # It closes over ``listener``, bound below — the pipeline only
        # awaits it once states are flowing, long after startup, and the
        # pipeline itself bounds + swallows any failure (HACommandError
        # from a not-connected listener included): fire-and-forget, the
        # worker and every counter are untouched (invariants 6/13).
        event_sink: Callable[[Transition, str, dict[str, Any]], Awaitable[None]] | None = None
        if _playback_events_enabled():

            async def _playback_sink(
                transition: Transition, entity_id: str, row: dict[str, Any] | None
            ) -> None:
                # D4 payload, verbatim: kind/entity_id/provider/
                # provider_item_id/track_id always; title/artist/album
                # only when the row carries them (omitted, never null);
                # no user field (telemetry is user-less by design). The
                # pipeline guarantees a row (both no-row paths fire
                # nothing -- unit-03 contract); a None here would be a
                # pipeline bug, and this raise surfaces it into the
                # pipeline's swallow + log instead of a silent KeyError.
                if row is None:
                    raise RuntimeError("playback sink invoked without a track row")
                payload: dict[str, Any] = {
                    "kind": transition.kind,
                    "entity_id": entity_id,
                    "provider": transition.provider,
                    "provider_item_id": transition.item_id,
                    "track_id": row["id"],
                }
                for key in ("title", "artist", "album"):
                    if row.get(key) is not None:
                        payload[key] = row[key]
                await listener.call(
                    {
                        "type": "fire_event",
                        "event_type": PLAYBACK_EVENT,
                        "event_data": payload,
                    }
                )

            event_sink = _playback_sink
        pipeline = TelemetryPipeline(database, event_sink=event_sink)
        # Deferred closure over the later-constructed bridge (the
        # circular dependency, broken deliberately): HAEventListener
        # requires the command pair up front while HaBridge's frozen
        # contract takes the listener. The lambda resolves ``bridge``
        # only when a command event arrives — long after startup, so it
        # is bound; it returns the coroutine, satisfying U1's
        # CommandCallback (Callable[[dict], Awaitable[None]]). No
        # listener (tokenless) -> no bridge and no second subscribe
        # (intent-6 behaviour unchanged).
        listener = HAEventListener(
            ha,
            pipeline.ingest,
            command_callback=lambda event: bridge.handle_command(event),
            command_event_type=COMMAND_EVENT,
        )
        bridge = HaBridge(database, ma, listener, mirror)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        await database.open()
        await database.migrate()
        try:
            await _bootstrap_subsonic_credentials(database)
        except Exception as exc:
            # Belt on braces (the helper guards internally): credentials
            # are optional and must never block start, the same shape as
            # the scope reconcile below (unit-03 criterion 6).
            logger.warning("subsonic credential bootstrap failed at startup: %s", exc)
        try:
            # U05: the stored sign-in credential is only readable once the file
            # exists, so the live client is pointed at the effective token here
            # (option still wins; nothing found leaves the boot-time client
            # untouched, which keeps the tokenless request bytes unchanged).
            await apply_ma_token(database, ma, ma_auth)
        except Exception as exc:
            # Same degradation shape as the two below: a credential the app
            # cannot read must not block start.
            logger.warning("MA credential resolution failed at startup: %s", exc)
        try:
            await scope.reconcile_with_ma(database, ma)
        except MAError as exc:
            # MA may legitimately be down at start (unit 03 criterion 6):
            # the app still serves. The scope re-reconciles at the next
            # start or via POST /api/providers/refresh.
            logger.warning("provider scope reconcile failed at startup: %s", exc)
        if pipeline is not None:
            await pipeline.start()
        if listener is not None:
            await listener.start()
        if mirror is not None:
            # D5 startup trigger: scheduled, never awaited — app start does
            # not block on MA (a down MA logs its failure inside the sync;
            # the stateless read means any later sync converges).
            mirror.request_sync()
        try:
            yield
        finally:
            # Stop the mirror first: its commands ride the MA client only
            # (no listener/worker interaction), and cancelling it before
            # everything else means an in-flight reconcile can never race
            # the DB close (its next run converges statelessly).
            if mirror is not None:
                await mirror.stop()
            # Drain scheduled command-result fires next (they go over the
            # listener), then listener (no new events), then the worker;
            # all before the DB closes, since the worker writes to it.
            if bridge is not None:
                await bridge.drain()
            if listener is not None:
                await listener.stop()
            if pipeline is not None:
                await pipeline.stop()
            await database.close()
            await ma.aclose()

    application = FastAPI(title="Sonduit", version="1.0.0", lifespan=lifespan)
    application.state.db = database
    application.state.ma = ma
    application.state.telemetry = pipeline
    application.state.ha_listener = listener
    application.state.ha_bridge = bridge
    application.state.ma_playlist_mirror = mirror
    # U05's needs-reauth flag + the sign-in state store (lazily built in the
    # route module); the SPA reads the flag through GET /api/ma/status.
    application.state.ma_auth = ma_auth
    # D4's media map, resolved ONCE here (the frozen contract's "create_app
    # reads it once at startup"): one manifest is then internally consistent
    # even if the option changes underneath it, the same reason the scan root
    # is resolved once per request. Empty (the default) = the mode is off, no
    # disk is read, and max_bytes keeps its honest 400 budget_unsupported.
    application.state.sync_media_path = sync_media_path(os.environ)
    register_ma_error_handlers(application)
    register_playback_error_handlers(application)
    register_playlist_error_handlers(application)
    register_scope_error_handlers(application)
    register_track_error_handlers(application)
    register_subsonic_error_handlers(application)
    register_sync_error_handlers(application)

    @application.middleware("http")
    async def resolve_ingress_path(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        prefix = normalize_ingress_path(request.headers.get(INGRESS_PATH_HEADER, ""))
        request.state.ingress_path = prefix
        path = request.scope["path"]
        if prefix and (path == prefix or path.startswith(prefix + "/")):
            request.scope["path"] = path[len(prefix) :] or "/"
        return await call_next(request)

    allow_ips = resolve_allow_ips(ingress_allow_ip)

    @application.middleware("http")
    async def restrict_ingress_source(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """B1 (HA app security docs): with the gate enabled, only the
        allowlisted peers — plus in-container loopback for the image
        healthcheck — reach the app at all; everything else is a 403 before
        any routing, auth, or protocol handling (plain 403: a network-layer
        denial is not a Subsonic-protocol failure, so no envelope).
        D7 widened the option to a comma-separated list, so a LAN sync
        client can be named beside the HA host. Registered last, so it runs
        OUTERMOST — before the ingress-path rewrite too."""
        if allow_ips is not None and not peer_allowed(
            request.client.host if request.client else None, allow_ips
        ):
            return Response(status_code=403)
        return await call_next(request)

    application.include_router(health_router, prefix="/api")
    application.include_router(ma_router, prefix="/api")
    # U04's read-only MA connection-truth router (app-distribution): route-less by
    # design like whoami, so it rides the same `/api` prefix and the same ingress
    # middleware, and registers no exception handler (invariant 23).
    application.include_router(ma_status_router, prefix="/api")
    # U05's self-service sign-in routes: the same /api mount and the same ingress
    # middleware as everything else (invariants 10/14), so both ingress shapes
    # reach login/callback/disconnect/credential. Registers no exception handler —
    # the routes answer their own failure arms (invariant 23).
    application.include_router(ma_auth_router, prefix="/api")
    application.include_router(playback_router, prefix="/api")
    application.include_router(playlists_router, prefix="/api")
    application.include_router(providers_router, prefix="/api")
    # The stats router carries its own /api/stats prefix (frozen contract), so no
    # prefix argument here — a second one would double it.
    application.include_router(stats_router)
    # The surprise router carries its own /api/library prefix (frozen contract), so
    # no prefix argument here — a second one would double it.
    application.include_router(surprise_router)
    application.include_router(telemetry_router, prefix="/api")
    application.include_router(tracks_router, prefix="/api")
    # U6's one-line identity router (unit spec's "new one-line router" option) —
    # route-less by design, so it rides the same `/api` prefix as health,
    # telemetry and tracks rather than carrying its own.
    application.include_router(whoami_router, prefix="/api")
    # The sync router carries its own /api/sync prefix (frozen contract), so no
    # prefix argument here — a second one would double it.
    application.include_router(sync_router)
    include_subsonic(application)
    static_dir = resolve_static_dir()
    if static_dir.is_dir():
        # "Which dir won" must be answerable from container logs (an
        # empty-but-valid dir otherwise 404s / with no diagnostic).
        logger.info("serving static from %s", static_dir)
        application.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return application
