"""Subsonic credential repository (subsonic-api unit 01, D2).

One bootstrap row per install, keyed by the UNIQUE username. Two secrets,
two deliberate at-rest forms (the home-server threat model accepted in the
intent's D2):

- ``password_secret`` is stored recoverable (cleartext) by design (fact 2):
  Subsonic salt+token auth verifies md5(password + salt), so verification is
  impossible from a hash — the secret must be recoverable to auth.
- ``api_key_hash`` is hashed at rest: a comma-separated list of sha256
  hexdigests (A1), each compared with hmac.compare_digest — the OS risk
  model (a DB file read does not yield usable keys).

Raw SQL on the single shared connection (invariant 5); the write path runs
in one explicit transaction (invariant 17); created_at/updated_at are UTC
ISO-8601 TEXT stamped via now_utc() (invariant 16).
"""

import hashlib
import hmac

from .database import Database, now_utc

_COLUMNS = "user_id, username, password_secret, api_key_hash, created_at, updated_at"


def create_api_key_hash(key: str) -> str:
    """The at-rest form of one API key: sha256 hexdigest (A1)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


async def upsert_bootstrap(
    db: Database,
    user_id: str,
    username: str,
    password: str,
    api_keys: list[str] | None,
) -> dict:
    """Upsert the single credential row keyed by username (D2/R6).

    ``ON CONFLICT(username) DO UPDATE`` refreshes user_id, password_secret,
    api_key_hash and updated_at in place: a re-run leaves exactly one row
    and created_at keeps its first-insert stamp (invariant 16 stamps once).
    Every valid key in ``api_keys`` is stored, comma-joined as sha256
    hexdigests (A1); None or an empty list stores NULL. The >=32-char
    admission rule lives in the lifespan bootstrap helper (A6), not here:
    the repo hashes what it is given. INSERT + read-back share one
    transaction (invariant 17). Returns the final row dict.
    """
    api_key_hash = ",".join(create_api_key_hash(key) for key in api_keys) if api_keys else None
    stamp = now_utc()
    async with db.transaction():
        await db.execute(
            "INSERT INTO subsonic_credentials"
            " (user_id, username, password_secret, api_key_hash, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(username) DO UPDATE SET"
            " user_id = excluded.user_id,"
            " password_secret = excluded.password_secret,"
            " api_key_hash = excluded.api_key_hash,"
            " updated_at = excluded.updated_at",
            (user_id, username, password, api_key_hash, stamp, stamp),
        )
        rows = await db.query(
            f"SELECT {_COLUMNS} FROM subsonic_credentials WHERE username = ?",
            (username,),
        )
    return rows[0]


async def get_by_username(db: Database, username: str) -> dict | None:
    """The credential row for a username, case-insensitive (NOCASE)."""
    rows = await db.query(
        f"SELECT {_COLUMNS} FROM subsonic_credentials WHERE username = ? COLLATE NOCASE",
        (username,),
    )
    return rows[0] if rows else None


async def get_by_api_key(db: Database, key: str) -> dict | None:
    """The credential row whose stored key list contains this key (A1).

    The candidate is hashed once and constant-time-compared against each
    comma-separated member; the table is small (one bootstrap row per
    install, home-server scale), so scanning rows with a stored hash is
    proportionate.
    """
    digest = create_api_key_hash(key)
    rows = await db.query(
        f"SELECT {_COLUMNS} FROM subsonic_credentials WHERE api_key_hash IS NOT NULL"
    )
    for row in rows:
        for stored in row["api_key_hash"].split(","):
            if hmac.compare_digest(digest, stored):
                return row
    return None
