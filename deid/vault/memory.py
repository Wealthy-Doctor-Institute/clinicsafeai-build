"""In-memory TokenVault for M1 (spec section 9). Nothing is written to disk; the mapping is
lost when the engine stops. The encrypted SQLCipher vault replaces it in M3."""

from __future__ import annotations

import threading

from contracts import TOKENIZED_CATEGORIES

from .tokens import new_token, normalize_value, restore_codes, tokens_in

_MAX_ATTEMPTS = 100


class InMemoryTokenVault:
    """Implements contracts.TokenVault."""

    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], str] = {}       # (category, normalized value) -> token
        self._values: dict[str, str] = {}                   # token -> value as first seen
        self._documents: dict[str, set[str]] = {}           # token -> doc ids
        # The value as each document writes it (QA-021): a note that says "Grace Liu" gets that
        # spelling back, also when another note wrote "GRACE LIU" first.
        self._written: dict[tuple[str, str], str] = {}      # (token, doc id) -> value as first seen there
        self._order: dict[str, int] = {}                    # doc id -> when it was first seen
        self._lock = threading.Lock()
        self._lists: dict = {"always": [], "never": []}       # the clinic's word lists (D-47), in memory only

    def word_lists(self) -> dict:
        with self._lock:
            return {"always": list(self._lists["always"]), "never": list(self._lists["never"])}

    def set_word_lists(self, lists: dict) -> None:
        with self._lock:
            self._lists = {"always": list(lists.get("always", [])), "never": list(lists.get("never", []))}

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
            self._written.setdefault((token, doc_id), value.strip())
            self._order.setdefault(doc_id, len(self._order))
            return token

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        with self._lock:
            found = tokens_in(text)
            # The document these codes come from: the one that holds most of them, the latest on a tie.
            seen: dict[str, int] = {}
            for token in found:
                for doc_id in self._documents.get(token, ()):
                    seen[doc_id] = seen.get(doc_id, 0) + 1
            source = max(seen, key=lambda d: (seen[d], self._order[d])) if seen else None

            def value_of(token: str) -> str | None:
                if token not in self._values:
                    return None
                if (token, source) in self._written:
                    return self._written[(token, source)]
                docs = sorted(self._documents.get(token, ()), key=self._order.get)
                return self._written.get((token, docs[-1]), self._values[token]) if docs else self._values[token]

            return restore_codes(text, value_of)
