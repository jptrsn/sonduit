"""The MA sign-in credential: schema v9, the repo surface, the resolution order,
and the client's ``auth/token/create`` (app-distribution U05).

Every test cites the invariant or completion criterion it guards.

* **schema v9** — ``ma_credentials`` arrives through ``MIGRATIONS`` only (R7's
  base-STATEMENTS pin, the ``test_db_migrate.py`` pattern), lands on fresh and on
  upgraded files, and its single-row semantics are pinned BY THE CONSTRAINT: a
  second row is rejected by SQLite, not merely discouraged by the writers
  (criterion 1).
* **the repo surface** — one row, replaced rather than merged, ``created_at``
  stamped by ``now_utc()`` (invariant 16), a blank token refused, disconnect
  idempotent and MA-free (criterion 7).
* **the resolution order** — option beats DB; DB used when the option is absent or
  blank; neither is today's unauthenticated behaviour unchanged (criterion 2).
* **the client** — exactly ONE new command, ``auth/token/create`` with
  ``{"name": "sonduit"}``, in the shape of ``music-assistant/client`` v1.8.1
  ``music_assistant_client/auth.py:26-40`` — read at that tag on 2026-12-05, which
  is the frozen contract's shape source. MockMA supplies fixture data only, so the
  command shape is never pinned against the mock (AGENTS.md's fixtures-drift trap)
  (criteria 7/8).
* **needs-reauth plumbing** — an auth failure raises the flag only for the stored
  credential, and a successful command clears it (criterion 6).
"""

import ast
import inspect
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.db.database import Database, now_utc
from app.db.ma_credentials import (
    ROW_ID,
    delete_credential,
    get_credential,
    store_credential,
)
from app.db.schema import MIGRATIONS, SCHEMA_VERSION, STATEMENTS
from app.ma.client import MAAuthenticationError, MusicAssistantClient
from app.ma.config import TOKEN_ENV, MAConfig
from app.ma.credentials import (
    TOKEN_SOURCES,
    MaAuthState,
    MaToken,
    apply_ma_token,
    needs_reauth,
    resolve_ma_token,
)
from tests.ma_fixtures import BASE, MINTED_TOKEN, TOKEN, MockMA

CLIENT_SOURCE = Path(inspect.getfile(MusicAssistantClient)).read_text(encoding="utf-8")


# --------------------------------------------------------------------- schema v9


async def _versions(database) -> list[int]:
    rows = await database.query("SELECT version FROM schema_version ORDER BY version")
    return [row["version"] for row in rows]


async def _table(database, name: str) -> list[dict]:
    return await database.query(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    )


async def _credential_columns(database) -> set[str]:
    rows = await database.query("PRAGMA table_info(ma_credentials)")
    return {row["name"] for row in rows}


def test_migrations_ships_the_v4_through_v9_tuples():
    """Criterion 1: v9 is the only addition to the versioned list (the bump duty
    test_db_migrate.py documents; its pins and test_history/test_sync_* moved with
    this unit)."""
    assert [version for version, _ in MIGRATIONS] == [4, 5, 6, 7, 8, 9]


async def test_v9_lands_on_a_fresh_database(db):
    """Criterion 1: a fresh file carries the table, exactly the three columns the
    frozen contract names, their NOT NULLs, and the version row (invariant 16's
    TEXT DATETIME columns)."""
    assert SCHEMA_VERSION == 9
    assert await _credential_columns(db) == {"id", "token", "created_at"}
    assert await _versions(db) == [4, 5, 6, 7, 8, 9]
    rows = await db.query("PRAGMA table_info(ma_credentials)")
    assert {row["name"]: (row["type"], row["notnull"]) for row in rows} == {
        "id": ("INTEGER", 0),
        "token": ("TEXT", 1),
        "created_at": ("TEXT", 1),
    }


async def test_base_statements_alone_never_create_the_table(tmp_path):
    """R7's pin replayed for v9 (the ``test_db_migrate.py`` pattern): the table is
    MIGRATIONS-only, so a file that has not run migrate() has no credential surface
    to write into."""
    database = Database(tmp_path / "base-only.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        assert await _table(database, "ma_credentials") == []
        await database.migrate()
        assert await _credential_columns(database) == {"id", "token", "created_at"}
    finally:
        await database.close()


async def test_a_v8_database_upgrades_to_v9(tmp_path):
    """Criterion 1's "upgraded DB" arm: a file parked at v8 gains the table, lands
    on 9, and a re-migrate is a full no-op (schema objects and version rows)."""
    v8_tuples = [(version, statements) for version, statements in MIGRATIONS if version != 9]
    database = Database(tmp_path / "v8.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        for version, statements in v8_tuples:
            for statement in statements:
                if isinstance(statement, str):
                    await database.execute(statement)
            await database.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (version, "2026-01-01T00:00:00Z"),
            )
        assert await _versions(database) == [4, 5, 6, 7, 8]
        assert await _table(database, "ma_credentials") == []

        await database.migrate()

        assert await _versions(database) == [4, 5, 6, 7, 8, 9]
        assert await _credential_columns(database) == {"id", "token", "created_at"}
        snapshot = await database.query(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            " ORDER BY type, name"
        )
        await database.migrate()
        assert await _versions(database) == [4, 5, 6, 7, 8, 9]
        assert (
            await database.query(
                "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
                " ORDER BY type, name"
            )
            == snapshot
        )
    finally:
        await database.close()


async def test_the_single_row_is_pinned_by_a_constraint(db):
    """Criterion 1's "single-row semantics pinned": the DDL CHECKs the primary key
    to one literal id, and the pin asserts the constraint BITES by attempting the
    second insert. A CHECK that did not fire would leave "one row" resting on every
    writer behaving, which is exactly what the frozen contract refuses.

    The harness-sanity half (AGENTS.md's two-claim rule): the same assertion shows
    the good case still works — one row present after the rejected insert.
    """
    ddl = dict(MIGRATIONS)[9][0]
    assert re.search(r"id\s+INTEGER\s+PRIMARY\s+KEY", ddl), ddl
    assert re.search(r"CHECK\s*\(\s*id\s*=\s*1\s*\)", ddl), ddl
    await store_credential(db, "first-token")
    with pytest.raises(Exception) as raised:
        await db.execute(
            "INSERT INTO ma_credentials (id, token, created_at) VALUES (2, 'x', ?)",
            (now_utc(),),
        )
    assert "CHECK constraint failed" in str(raised.value)
    assert await db.scalar("SELECT COUNT(*) FROM ma_credentials") == 1


# ------------------------------------------------------------------ repo surface


async def test_store_then_read_the_row(db):
    """Criteria 3/4's storage half: the minted token round-trips as the one row."""
    assert await get_credential(db) is None
    row = await store_credential(db, "minted-long-lived-token")
    assert row["token"] == "minted-long-lived-token"
    assert row["id"] == ROW_ID
    assert await get_credential(db) == row


async def test_created_at_is_now_utc_format(db):
    """Invariant 16: ``created_at`` is the fixed-width UTC ISO-8601 TEXT
    ``now_utc()`` produces — parsed back, so the shape is checked rather than
    pattern-matched, and the stamp is recent rather than a constant."""
    row = await store_credential(db, "t")
    parsed = datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    assert abs((datetime.now(UTC) - parsed).total_seconds()) < 120


async def test_store_replaces_rather_than_adds(db):
    """A completed sign-in REPLACES the row (frozen contract): one row, the new
    token, and a fresh ``created_at`` — the row describes the token it currently
    holds, so "connected since" cannot describe a token MA no longer accepts."""
    first = await store_credential(db, "old-token")
    second = await store_credential(db, "new-token")
    assert await db.scalar("SELECT COUNT(*) FROM ma_credentials") == 1
    assert (await get_credential(db))["token"] == "new-token"
    assert second["id"] == first["id"] == ROW_ID
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z", second["created_at"])


@pytest.mark.parametrize("value", ["", "   ", "\t"])
async def test_a_blank_token_is_refused(db, value):
    """An empty token is the same arm as no credential (the options bridge's own
    blank rule); storing it would report "connected" while sending no
    ``Authorization`` header — a lie on the Status page."""
    with pytest.raises(ValueError):
        await store_credential(db, value)
    assert await get_credential(db) is None


async def test_delete_reports_whether_a_credential_was_connected(db):
    """Criterion 7: disconnect deletes the row and is idempotent; the second call
    is still a success, reported as "there was nothing to disconnect"."""
    await store_credential(db, "t")
    assert await delete_credential(db) is True
    assert await get_credential(db) is None
    assert await delete_credential(db) is False
    assert await db.scalar("SELECT COUNT(*) FROM ma_credentials") == 0


async def test_delete_issues_no_ma_command(db):
    """Criterion 7's other half: disconnecting touches NO MA (no
    ``auth/token/revoke`` — no token id is persisted, so MA-side revocation stays a
    manual MA Settings → Profile step, intent Non-goals)."""
    mock = MockMA()
    client = mock.client()
    await store_credential(db, MINTED_TOKEN)
    try:
        await delete_credential(db)
    finally:
        await client.aclose()
    assert mock.requests == []


# ------------------------------------------------------------ resolution order


@pytest.fixture(autouse=True)
def _token_env_scrubbed(monkeypatch):
    """Hermeticity (conftest's leak class): the helper reads ``MA_ACCESS_TOKEN`` at
    call time, so a token exported on the dev host would silently flip every arm."""
    monkeypatch.delenv(TOKEN_ENV, raising=False)


async def test_option_beats_the_stored_credential(db, monkeypatch):
    """Criterion 2, arm 1: a non-blank option wins even when a row exists — D3's
    override semantics, the operator's explicit token is authoritative."""
    await store_credential(db, "stored-token")
    monkeypatch.setenv(TOKEN_ENV, "option-token")
    assert await resolve_ma_token(db) == MaToken("option-token", "option")


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
async def test_stored_credential_used_when_the_option_is_blank(db, monkeypatch, blank):
    """Criterion 2, arm 2: whitespace is the bridge's blank rule and falls through
    to the stored credential."""
    await store_credential(db, "stored-token")
    monkeypatch.setenv(TOKEN_ENV, blank)
    assert await resolve_ma_token(db) == MaToken("stored-token", "signin")


async def test_stored_credential_used_when_the_option_is_absent(db):
    """Criterion 2, arm 2 (absent): the variable not in the environment at all."""
    await store_credential(db, "stored-token")
    assert await resolve_ma_token(db) == MaToken("stored-token", "signin")


async def test_no_credential_at_all_is_the_unauthenticated_arm(db):
    """Criterion 2, arm 3: neither source ⇒ no token and source ``"none"`` — the
    value the client turns into "send no Authorization header" (invariant 18), so
    the tokenless behaviour is unchanged rather than newly broken."""
    assert await resolve_ma_token(db) == MaToken("", "none")


async def test_the_resolution_helper_is_the_single_source():
    """The frozen contract's "one helper, used wherever the MA client is
    constructed": the effective token is obtained only through
    :mod:`app.ma.credentials`, asserted structurally so a second, divergent
    precedence cannot appear in a route module."""
    from app import ma_auth
    from app.api import ma_status

    credentials_source = Path(resolve_ma_token.__code__.co_filename).read_text(encoding="utf-8")
    for module in (ma_status, ma_auth):
        source = Path(module.__file__).read_text(encoding="utf-8")
        # Reach the credential through the one module, never by re-deriving it.
        assert "from app.ma.credentials import" in source, module.__name__
        # Read from the AST, not the text: a docstring may mention the env while
        # the code never touches it.
        tree = ast.parse(source)
        touched = [
            ast.unparse(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr == "environ"
        ]
        assert touched == [], f"{module.__name__} reads the token env at {touched}"
    # The status route cannot read the token even by accident: it does not import
    # the repository at all (it reports existence, supplied by the helper).
    assert "ma_credentials" not in Path(ma_status.__file__).read_text(encoding="utf-8")
    # The precedence itself lives in exactly one place.
    assert "def resolve_ma_token" in credentials_source
    # And the table has exactly one SQL reader/writer in the app tree: the
    # repository module (its DDL lives in the schema). Anything else naming it in a
    # statement is a second, unreviewed path to the bearer secret.
    app_dir = Path(inspect.getfile(MusicAssistantClient)).parent.parent
    sql = re.compile(r"\b(?:FROM|INTO|UPDATE)\s+ma_credentials\b")
    namers = sorted(
        path.relative_to(app_dir).as_posix()
        for path in app_dir.rglob("*.py")
        if sql.search(path.read_text(encoding="utf-8"))
    )
    assert namers == ["db/ma_credentials.py"], namers


# ------------------------------------------------------------------ MA client


@pytest.fixture
async def ma() -> tuple[MockMA, MusicAssistantClient]:
    mock = MockMA()
    client = mock.client()
    try:
        yield mock, client
    finally:
        await client.aclose()


async def test_create_token_issues_the_pinned_command(ma) -> None:
    """Criterion 8: ONE command, exactly ``auth/token/create``, args exactly
    ``{"name": name}``.

    The shape source is the frozen contract's citation —
    ``music-assistant/client`` v1.8.1 ``music_assistant_client/auth.py:26-40``::

        async def create_token(self, name: str, user_id: str | None = None) -> str:
            result: str = await self.client.send_command(
                "auth/token/create", name=name, user_id=user_id
            )
            return result

    Read at that tag on 2026-12-05. The args object is asserted WHOLE, so a renamed
    or extra arg goes red here, and the returned string is MA's raw JSON result.
    """
    mock, client = ma
    token = await client.create_token("sonduit")
    assert token == MINTED_TOKEN
    assert len(mock.requests) == 1
    request, body = mock.requests[0]
    assert request.url.path == "/api"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert set(body) == {"message_id", "command", "args"}
    assert body["command"] == "auth/token/create"
    assert body["args"] == {"name": "sonduit"}


async def test_create_token_signature_has_no_user_id(ma) -> None:
    """The cited source makes ``user_id`` **admin-only**; a non-admin minting a
    token for another user would be a privilege escalation, so the parameter is
    deliberately absent from this signature rather than accepted-and-ignored."""
    assert list(inspect.signature(MusicAssistantClient.create_token).parameters) == [
        "self",
        "name",
    ]


def _sign_in_token_name() -> str:
    """The literal the callback route passes to ``create_token`` (frozen contract:
    no user-configurable token name)."""
    from app import ma_auth

    names = re.findall(
        r"create_token\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", Path(ma_auth.__file__).read_text()
    )
    assert names == ["MA_TOKEN_NAME"], names
    literal = re.search(r'MA_TOKEN_NAME\s*=\s*"([^"]+)"', Path(ma_auth.__file__).read_text())
    assert literal is not None
    return literal.group(1)


async def test_the_token_name_is_the_fixed_literal(ma) -> None:
    """The MA-side token list always carries the one name ``sonduit`` — asserted at
    the wire, not by grepping a string that could be dead code."""
    mock, client = ma
    assert _sign_in_token_name() == "sonduit"
    await client.create_token(_sign_in_token_name())
    assert mock.requests[-1][1]["args"] == {"name": "sonduit"}


# The client's frozen command vocabulary. ``players/cmd/{action}`` is ONE template
# over the Literal-whitelisted transport actions (intent 5 D6), listed with the
# action unsubstituted as the source spells it.
CLIENT_COMMANDS = {
    "providers",
    "music/browse",
    "music/search",
    "music/tracks/preview",
    "players/all",
    "music/item_by_uri",
    "player_queues/play_media",
    "player_queues/get_active_queue",
    "player_queues/items",
    "players/cmd/{action}",
    "music/playlists/library_items",
    "music/playlists/create_playlist",
    "music/playlists/add_playlist_tracks",
    "music/playlists/remove",
    "tasks/get",
    "music/playlists/playlist_tracks",
    "auth/token/create",
}


def _client_commands() -> set[str]:
    """Every command name the client can send, read from its own AST.

    A call-count or string-allowlist test cannot see a command a future unit adds;
    this reads the first argument of every ``self._command(...)`` in the module, so
    an added method is a visible change to the set. An f-string template is
    reconstructed with each interpolation slot written ``{expression}``, so
    ``f"players/cmd/{action}"`` is pinned as ``players/cmd/{action}`` — the shape
    MA sees with one action substituted (the action itself is Literal-whitelisted
    by invariant 2's client surface).
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(CLIENT_SOURCE)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "_command" and node.args):
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.add(first.value)
        elif isinstance(first, ast.JoinedStr):
            parts: list[str] = []
            for value in first.values:
                if isinstance(value, ast.Constant):
                    parts.append(str(value.value))
                else:
                    parts.append("{" + ast.unparse(value.value) + "}")
            found.add("".join(parts))
    return found


def test_the_client_command_set_gained_exactly_auth_token_create():
    """Criterion 7: the command set gained EXACTLY ``auth/token/create`` — and
    nothing else. Invariant 2/D5 and invariant 30's new qualification sentence:
    this is the intent's only credential-creation write, reachable only from the
    sign-in callback. Any additional command name goes red, and so does dropping
    this one. ``auth/token/revoke`` is an intent Non-goal (no token id persisted)."""
    commands = _client_commands()
    assert commands == CLIENT_COMMANDS, (
        f"unexpected: {sorted(commands - CLIENT_COMMANDS)}; "
        f"missing: {sorted(CLIENT_COMMANDS - commands)}"
    )
    assert not any("revoke" in name for name in commands)


def test_the_credential_grammar_is_the_frozen_vocabulary():
    """The wire vocabulary U04 reserved and U05 activates: exactly three sources,
    and the status model's Literal is the same set (pinned in
    ``test_ma_status_api.py`` against the published schema)."""
    assert set(TOKEN_SOURCES) == {"option", "signin", "none"}


# --------------------------------------------------------- needs-reauth plumbing


def test_the_flag_raises_only_for_the_stored_credential():
    """Criterion 6: an auth failure while the DB credential is live sets the flag;
    the same failure under the operator's option token never does — a Connect
    button cannot fix an option-managed token, so offering one would mislead."""
    signin = MaAuthState(token_source="signin")
    signin.note_auth_error()
    assert signin.needs_reauth is True

    for source in ("option", "none"):
        state = MaAuthState(token_source=source)
        state.note_auth_error()
        assert state.needs_reauth is False


def test_the_flag_clears_on_success_signin_and_disconnect():
    """Criterion 6's clearing arms: a successful MA call, or a completed sign-in."""
    state = MaAuthState(token_source="signin")
    state.note_auth_error()
    state.note_success()
    assert state.needs_reauth is False

    state.note_auth_error()
    state.signed_in()
    assert state.needs_reauth is False
    assert state.token_source == "signin"

    state.note_auth_error()
    state.disconnected()
    assert state.needs_reauth is False
    assert state.token_source == "none"


def test_attaching_a_credential_never_clears_the_flag():
    """Boot and disconnect ATTACH a credential; neither is evidence MA accepted
    anything, so only ``note_success``/``signed_in`` may clear the banner."""
    state = MaAuthState(token_source="signin")
    state.note_auth_error()
    state.attach(MaToken("whatever", "signin"))
    assert state.needs_reauth is True


def test_needs_reauth_is_false_when_the_live_source_changed():
    """The surfaced value is gated on the credential resolved NOW: a stale flag
    from a stored token must not offer Connect once the option supplies the token."""
    state = MaAuthState(token_source="signin")
    state.note_auth_error()
    assert needs_reauth(state, MaToken("stored", "signin")) is True
    assert needs_reauth(state, MaToken("option", "option")) is False
    assert needs_reauth(state, MaToken("", "none")) is False
    assert needs_reauth(None, MaToken("stored", "signin")) is False


async def test_a_command_through_the_client_raises_and_clears_the_flag():
    """The plumbing is real, not a pair of setters: an auth-failing command on a
    client attached to the state raises the flag, and a succeeding one clears it.
    Driven through MockMA's auth-failure arm, not a mock of the client method."""
    state = MaAuthState(token_source="signin")
    mock = MockMA()
    client = mock.client()
    client.note_auth_state(state)
    try:
        await client.list_providers()
        assert state.needs_reauth is False
        mock.reject_token = True
        with pytest.raises(MAAuthenticationError):
            await client.list_providers()
        assert state.needs_reauth is True
        mock.reject_token = False
        await client.list_providers()
        assert state.needs_reauth is False
    finally:
        await client.aclose()


async def test_the_option_credential_never_raises_the_flag():
    """Criterion 6's third arm at the client boundary."""
    state = MaAuthState(token_source="option")
    mock = MockMA(reject_token=True)
    client = MusicAssistantClient(
        MAConfig(base_url=BASE, access_token=TOKEN), transport=mock.transport()
    )
    client.note_auth_state(state)
    try:
        with pytest.raises(MAAuthenticationError):
            await client.list_providers()
        assert state.needs_reauth is False
    finally:
        await client.aclose()


async def test_apply_ma_token_points_the_live_client_and_adopts_the_source(db, monkeypatch):
    """The create_app seam: the helper resolves, writes the header, and records the
    source on the flag (which is what needs_reauth gates on)."""
    mock = MockMA()
    client = mock.client()
    state = MaAuthState()
    await store_credential(db, "stored-token")
    token = await apply_ma_token(db, client, state)
    assert token == MaToken("stored-token", "signin")
    assert state.token_source == "signin"
    assert client._http.headers["authorization"] == "Bearer stored-token"

    monkeypatch.setenv(TOKEN_ENV, "option-token")
    token = await apply_ma_token(db, client, state, force=True)
    assert token == MaToken("option-token", "option")
    assert state.token_source == "option"
    assert client._http.headers["authorization"] == "Bearer option-token"


async def test_apply_ma_token_leaves_a_tokenless_client_tokenless(db):
    """Criterion 2's "unchanged" at the seam: with neither source the header stays
    absent — the request bytes are what they were before U05."""
    mock = MockMA()
    client = MusicAssistantClient(MAConfig(base_url=BASE), transport=mock.transport())
    state = MaAuthState()
    token = await apply_ma_token(db, client, state)
    assert token == MaToken("", "none")
    assert "authorization" not in {k.lower() for k in client._http.headers}


async def test_set_access_token_removes_the_header_when_blank():
    """Invariant 18's "header omitted when the token is empty" survives a
    disconnect: blanking the token REMOVES the header rather than sending
    ``Bearer ``."""
    mock = MockMA()
    client = mock.client()
    assert "authorization" in {k.lower() for k in client._http.headers}
    client.set_access_token("   ")
    assert "authorization" not in {k.lower() for k in client._http.headers}
    client.set_access_token("back-again")
    assert client._http.headers["authorization"] == "Bearer back-again"
