"""Desktop-mode authentication: one random bearer token per launch (R1.2, CLAUDE.md invariant 10).

The shell reads the token from the engine's start-up line and hands it to the UI. Server-mode
sessions (`require_session`, decision D-2) are added in M5.
"""

from __future__ import annotations

import secrets

_SCHEME = "Bearer "


def new_token() -> str:
    return secrets.token_urlsafe(32)


def authorized(header: str | None, token: str) -> bool:
    """True only for exactly `Bearer <token>`; compared in constant time."""
    if not header or not header.startswith(_SCHEME):
        return False
    return secrets.compare_digest(header[len(_SCHEME):].encode("utf-8"), token.encode("utf-8"))
