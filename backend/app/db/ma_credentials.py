"""Music Assistant sign-in credential repository (app-distribution unit 05, D3).

Exactly one row (``id`` CHECK-ed to 1) holds the long-lived token sonduit minted
for itself over MA ``auth/token/create`` when the user signed in at MA's own
login page (intent F6). It is the second token source invariant 18 was amended to
name: ``MA_ACCESS_TOKEN`` (post options bridge) wins, this row is the fallback,
and no row at all is today's unauthenticated behaviour.

The token is a bearer credential for the user's MA server, so the surface is
deliberately narrow: no listing, no partial read, and no route may serialize it
(the frozen contract's "never returned by any GET, never logged, never in a URL";
the names-only logging precedent is ``app/ha_options.py``). Raw SQL on the single
shared connection (invariant 5); the write path runs in one explicit transaction
(invariant 17); ``created_at`` is UTC ISO-8601 TEXT stamped via now_utc()
(invariant 16) and re-stamped on a replace, because a replacement is a NEW token
rather than an edit of the old one.
"""

from .database import Database, now_utc

# The single row's only legal id (schema.py's v9 CHECK (id = 1)).
ROW_ID = 1

_COLUMNS = "id, token, created_at"


async def get_credential(db: Database) -> dict | None:
    """The stored row (``{"id", "token", "created_at"}``), or None when signed out.

    The ONLY reader of the token; callers must treat its ``token`` as a secret —
    ``GET /api/ma/status`` reports its *existence* as ``token_source: "signin"``
    and never this value.
    """
    rows = await db.query(f"SELECT {_COLUMNS} FROM ma_credentials WHERE id = ?", (ROW_ID,))
    return rows[0] if rows else None


async def store_credential(db: Database, token: str) -> dict:
    """Replace the row with ``token``, stamped now, in one transaction (invariant 17).

    ``INSERT OR REPLACE`` on the rowid-aliased primary key is a replace rather
    than an insert-then-delete, so a completed sign-in can never leave two rows
    or a gap: connecting again (or re-connecting after an MA-side revocation)
    overwrites the token AND re-stamps ``created_at`` — the row describes the
    token it currently holds, not the first sign-in ever performed. An empty or
    whitespace-only token is rejected here rather than stored: an empty token is
    the same arm as no credential (the options bridge's own blank rule) and
    storing it would report "connected" while sending no ``Authorization``
    header. Returns the final row.
    """
    if not token.strip():
        raise ValueError("an MA sign-in token must not be blank")
    stamp = now_utc()
    async with db.transaction():
        await db.execute(
            "INSERT OR REPLACE INTO ma_credentials (id, token, created_at) VALUES (?, ?, ?)",
            (ROW_ID, token, stamp),
        )
        rows = await db.query(f"SELECT {_COLUMNS} FROM ma_credentials WHERE id = ?", (ROW_ID,))
    return rows[0]


async def delete_credential(db: Database) -> bool:
    """Delete the row; True when a credential was connected, False when it was not.

    Disconnect is idempotent — deleting an absent row is a success, not an error —
    and it issues no MA command: there is no ``auth/token/revoke`` because no
    token id is persisted, so MA-side revocation stays a manual MA
    Settings → Profile step (intent Non-goals, F6 note in docs/ma-auth.md).
    """
    async with db.transaction():
        cursor = await db.execute("DELETE FROM ma_credentials WHERE id = ?", (ROW_ID,))
        return (cursor.rowcount or 0) > 0
