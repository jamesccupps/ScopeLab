"""Provider API keys, entered in the console and stored encrypted (AES-256-GCM).

The encryption key (SCOPELAB_CONSOLE_KEY) lives in the ScopeLab folder's .env, not in the database, so a copy of the database
alone doesn't reveal any API key. Keys are never sent back to the browser; only the last four characters are shown.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_keys(provider TEXT PRIMARY KEY, secret TEXT NOT NULL, last4 TEXT, updated TEXT NOT NULL);
"""


def _aead() -> AESGCM:
    raw = os.environ.get("SCOPELAB_CONSOLE_KEY", "")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except ValueError:
        key = b""
    if len(key) != 32:
        raise RuntimeError("SCOPELAB_CONSOLE_KEY is missing or not 32 bytes; keys can't be stored.")
    return AESGCM(key)


def _ensure(con) -> None:
    con.executescript(SCHEMA)


def set_key(provider: str, secret: str) -> str:
    secret = secret.strip()
    nonce = os.urandom(12)
    blob = nonce + _aead().encrypt(nonce, secret.encode(), provider.encode())
    with store.db() as con:
        _ensure(con)
        con.execute("INSERT INTO provider_keys(provider, secret, last4, updated) VALUES(?,?,?,?) "
                    "ON CONFLICT(provider) DO UPDATE SET secret=excluded.secret, last4=excluded.last4, updated=excluded.updated",
                    (provider, base64.b64encode(blob).decode(), secret[-4:], store.now()))
    return secret[-4:]


def get_key(provider: str) -> str | None:
    with store.db() as con:
        _ensure(con)
        row = con.execute("SELECT secret FROM provider_keys WHERE provider=?", (provider,)).fetchone()
    if not row:
        return None
    blob = base64.b64decode(row["secret"])
    return _aead().decrypt(blob[:12], blob[12:], provider.encode()).decode()


def delete_key(provider: str) -> bool:
    with store.db() as con:
        _ensure(con)
        return con.execute("DELETE FROM provider_keys WHERE provider=?", (provider,)).rowcount > 0


def summary() -> dict[str, dict]:
    with store.db() as con:
        _ensure(con)
        return {r["provider"]: {"last4": r["last4"], "updated": r["updated"]} for r in con.execute("SELECT provider, last4, updated FROM provider_keys")}
