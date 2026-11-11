"""In-memory TokenVault for M1 (spec section 9). Nothing is written to disk; the mapping is
lost when the engine stops. The encrypted SQLCipher vault replaces it in M3."""

from __future__ import annotations

import threading

from contracts import TOKENIZED_CATEGORIES

from .tokens import TOKEN_RE, new_token, normalize_value

_MAX_ATTEMPTS = 100


class InMemoryTokenVault:
    """Implements contracts.TokenVault."""

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], str] = {}       # (category, normalized value) -> token
        self._values: dict[str, str] = {}                   # token -> value as first seen
        self._documents: dict[str, set[str]] = {}           # token -> doc ids
        self._lock = threading.Lock()

    def token_for(self, category: str, value: str, doc_id: str) -> str:
        if category not in TOKENIZED_CATEGORIES:
            raise ValueError(f"category {category!r} is not tokenized")
        key = (category, normalize_value(category, value))
        if not key[1]:
            raise ValueError("cannot issue a token for an empty value")
        with self._lock:
            token = self._by_key.get(key)
            if token is None:
                for _ in range(_MAX_ATTEMPTS):
                    token = new_token(category)
                    if token not in self._values:           # collision check before issue (spec 9.1)
                        break
                else:
                    raise RuntimeError("could not issue a unique token")
                self._by_key[key] = token
                self._values[token] = value.strip()
            self._documents.setdefault(token, set()).add(doc_id)
            return token

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        restored = 0
        unknown: list[str] = []

        def swap(match) -> str:
            nonlocal restored
            token = match.group(0)
            with self._lock:
                value = self._values.get(token)
            if value is None:
                if token not in unknown:
                    unknown.append(token)
                return token
            restored += 1
            return value

        return TOKEN_RE.sub(swap, text), restored, unknown
