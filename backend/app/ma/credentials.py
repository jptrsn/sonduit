"""The MA bearer credential: resolution order and the in-process needs-reauth flag.

Invariant 18 (as amended by app-distribution D3) names TWO token sources and the
order between them — ``MA_ACCESS_TOKEN`` from the environment, after the
invariant-20 options bridge, then the credential stored in the app DB by the
sign-in flow, then nothing. :func:`resolve_ma_token` is that order in exactly one
place, so the boot-time client, ``GET /api/ma/status`` and the sign-in routes
cannot disagree about which token a request would carry.

The blank rule is the bridge's own (``app/ha_options.py`` exports a non-blank
string under its own name, and :meth:`app.ma.config.MAConfig.from_env` strips):
a blank or whitespace option is the same arm as an absent one, which is what
keeps "option beats DB" honest for ``MA_ACCESS_TOKEN="   "``.

:class:`MaAuthState` is the second half. MA can reject a token that used to work
(revoked in MA's Settings → Profile, or expired — the intent deliberately does
not pre-empt expiry, it makes the banner the re-entry). The flag lives in-process
on purpose: it is a *display* fact derived from the last observed command, not a
persisted claim about MA's state, and a restart re-derives it from the next call.
It is only ever raised for the stored credential — an operator-managed option
token is that operator's to fix, and sonduit must not offer a sign-in button that
cannot help them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.db.database import Database
from app.db.ma_credentials import get_credential

from .config import MAConfig

if TYPE_CHECKING:  # pragma: no cover - import cycle: client.py imports this module
    from .client import MusicAssistantClient

# The frozen wire vocabulary for "where is the MA token coming from". ``"signin"``
# is U05's stored-credential arm; ``app/api/ma_status.py`` publishes it as a
# Literal and this module is the only thing that can produce it.
TokenSource = Literal["option", "signin", "none"]
TOKEN_SOURCES: tuple[str, ...] = ("option", "signin", "none")


@dataclass(frozen=True)
class MaToken:
    """The effective MA bearer token and which source supplied it.

    ``token`` is a secret: it belongs in an ``Authorization`` header and nowhere
    else — never a response body, a log record, or a URL (invariant 18, intent
    D4). ``source`` is the safe half and is what surfaces to the SPA.
    """

    token: str
    source: TokenSource


async def resolve_ma_token(database: Database) -> MaToken:
    """The token to authenticate MA commands with, in the invariant-18 order.

    Reads the environment AT CALL TIME (never a cached settings object), so the
    bridge's view, a completed sign-in, and a disconnect are all reflected on the
    next call — the same per-request resolution ``GET /api/ma/status`` relies on.
    """
    env_token = MAConfig.from_env().access_token
    if env_token:
        return MaToken(env_token, "option")
    row = await get_credential(database)
    if row is not None and row["token"].strip():
        return MaToken(row["token"], "signin")
    # Neither source: the pre-U05 unauthenticated behaviour, unchanged — no
    # Authorization header at all (invariant 18: "header omitted when the token
    # is empty"), so MA answers exactly as it did before this unit existed.
    return MaToken("", "none")


async def apply_ma_token(
    database: Database,
    client: MusicAssistantClient,
    state: MaAuthState,
    *,
    force: bool = False,
) -> MaToken:
    """Resolve the credential and point the LIVE client at it (one seam, U05).

    Called at startup, after a completed sign-in, and after a disconnect — the
    three moments the effective credential can change while the process runs.
    ``client.set_access_token`` keeps the injected transport (a test's
    ``MockTransport`` stays wired).

    ``force`` distinguishes them: a sign-in/disconnect must overwrite whatever
    the client carries (that IS the state change), while a boot-time resolution
    that finds nothing writes nothing — an injected ``ma_client=`` built with a
    token stays as it was constructed, so U05 changes neither the boot-time nor
    the tokenless request bytes. When something does resolve, the flag adopts its
    source, which is what makes ``needs_reauth`` able to gate on the arm that
    actually failed.
    """
    token = await resolve_ma_token(database)
    if token.token or force:
        client.set_access_token(token.token)
    if token.source != "none":
        state.attach(token)
    return token


class MaAuthState:
    """The in-process ``needs_reauth`` flag for the stored sign-in credential.

    Raised by the MA client when a command is refused with 401/403 **while the
    live credential came from ``ma_credentials``**, cleared by a successful
    command or a completed sign-in. ``token_source`` mirrors what the live client
    is currently authenticated as, so the decision ("did the DB credential fail,
    or the option?") is made against the credential actually in use rather than
    against the DB row that may no longer be the effective one.
    """

    def __init__(self, token_source: TokenSource = "none") -> None:
        self.token_source: TokenSource = token_source
        self.needs_reauth: bool = False

    def attach(self, token: MaToken) -> None:
        """Record the credential the client was (re)built with.

        Deliberately does NOT clear :attr:`needs_reauth`: attaching is what the
        factory does at boot and what a disconnect does afterwards, and neither
        is evidence that MA accepted anything. Only ``note_success`` and
        ``signed_in`` — both real evidence — clear it.
        """
        self.token_source = token.source

    def note_auth_error(self) -> None:
        """A MA command came back 401/403: offer sign-in again if it was our token."""
        if self.token_source == "signin":
            self.needs_reauth = True

    def note_success(self) -> None:
        """A MA command succeeded: the credential in use demonstrably works."""
        self.needs_reauth = False

    def signed_in(self) -> None:
        """A sign-in completed and its token is now live."""
        self.token_source = "signin"
        self.needs_reauth = False

    def disconnected(self) -> None:
        """The stored credential is gone; there is nothing left to re-auth."""
        self.token_source = "none"
        self.needs_reauth = False


def needs_reauth(state: MaAuthState | None, token: MaToken) -> bool:
    """Whether the SPA should offer "Connect to Music Assistant" again.

    Two conditions, both required: the flag was raised while the STORED credential
    was live, AND the credential resolved NOW is still the stored one. The second
    half keeps the banner honest when the situation changed underneath it — an
    operator who set ``MA_ACCESS_TOKEN`` after a failure is not fixed by signing
    in, so the Connect button must not be offered for the option arm.
    """
    if state is None or not state.needs_reauth:
        return False
    return token.source == "signin"
