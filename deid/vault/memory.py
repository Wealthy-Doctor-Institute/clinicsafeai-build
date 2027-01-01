"""In-memory TokenVault for M1 (spec section 9). Nothing is written to disk; the mapping is
lost when the engine stops. The encrypted SQLCipher vault replaces it in M3."""

from __future__ import annotations

import threading
from datetime import date

from contracts import TOKENIZED_CATEGORIES
from contracts.codes import restore_codes, tokens_in

from ..names import NAME_TYPES
from .tokens import list_key, new_token, normalize_value, person_key, values_meant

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
        self._made_by: dict[str, str] = {}                  # token -> the doc it was issued for
        # One record per person (D-54): person key -> {role: the person's first token for it}.
        self._persons: dict[str, dict[str, str]] = {}
        self._person_tokens: set[str] = set()
        self._lock = threading.Lock()
        # The clinic's word lists (D-47) and remembered decisions (D-53), in memory only:
        # (lower-case text, category or "", action) -> entry, in the order they were made.
        self._entries: dict[tuple[str, str, str], dict] = {}

    def word_lists(self) -> dict:
        """The lists, in the shape `SqlCipherVault.word_lists()` gives."""
        with self._lock:
            out = {"always": [], "never": [], "remembered": []}
            for e in self._entries.values():
                if e["source"] == "review":
                    out["remembered"].append({"text": e["text"], "category": e["category"], "action": e["action"],
                                              "on": e["on"]})
                elif e["action"] == "replace":
                    out["always"].append({"text": e["text"], "category": e["category"]})
                else:
                    out["never"].append(e["text"])
            return out

    def set_word_lists(self, lists: dict) -> None:
        """As `SqlCipherVault.set_word_lists()`."""
        with self._lock:
            entries = {k: e for k, e in self._entries.items() if e["source"] == "review"}
            if "remembered" in lists:
                keep = {(list_key(e["text"]), e.get("category") or "", e["action"]) for e in lists["remembered"]}
                entries = {k: e for k, e in entries.items() if k in keep}
            rows = [(e["text"], e["category"], "replace") for e in lists.get("always", [])]
            rows += [(t, None, "keep") for t in lists.get("never", [])]
            for text, category, action in rows:
                entries[(list_key(text), category or "", action)] = {
                    "text": " ".join(text.split()), "category": category, "action": action, "source": "settings",
                    "on": date.today().isoformat()}
            self._entries = entries

    def remember(self, text: str, category: str | None, action: str, doc_id: str, now=None) -> None:
        """As `SqlCipherVault.remember()`; retention does not apply in memory."""
        if action not in ("replace", "keep") or (action == "replace") != bool(category):
            raise ValueError("an entry is replace with a type, or keep without one")
        key = (list_key(text), category or "", action)
        with self._lock:
            self._entries = {k: e for k, e in self._entries.items() if k[0] != key[0] or k[2] == action}
            self._entries.setdefault(key, {"text": " ".join(text.split()), "category": category or None,
                                           "action": action, "source": "review", "doc_id": doc_id,
                                           "on": (now.date() if now else date.today()).isoformat()})

    def forget_remembered(self, text: str, action: str, doc_id: str) -> None:
        """As `SqlCipherVault.forget_remembered()`."""
        with self._lock:
            self._entries = {k: e for k, e in self._entries.items()
                             if (k[0], k[2], e.get("doc_id")) != (list_key(text), action, doc_id)}

    def touch_remembered(self, entries, now=None) -> None:
        """Nothing to keep up to date in memory."""

    def token_for(self, category: str, value: str, doc_id: str) -> str:
        if category not in TOKENIZED_CATEGORIES:
            raise ValueError(f"category {category!r} is not tokenized")
        key = (category, normalize_value(category, value))
        if not key[1]:
            raise ValueError("cannot issue a token for an empty value")
        person = person_key(value) if category in NAME_TYPES else None
        with self._lock:
            token = self._by_key.get(key)
            if token is None and person is not None:
                token = self._persons.get(person, {}).get(category)
                if token is not None:
                    self._by_key[key] = token                 # one more spelling of the person
            if token is None:
                for _ in range(_MAX_ATTEMPTS):
                    token = new_token(category)
                    if token not in self._values:           # collision check before issue (spec 9.1)
                        break
                else:
                    raise RuntimeError("could not issue a unique token")
                self._by_key[key] = token
                self._values[token] = value.strip()
                self._made_by[token] = doc_id
            if person is not None:
                self._persons.setdefault(person, {}).setdefault(category, token)
                self._person_tokens.add(token)
            self._documents.setdefault(token, set()).add(doc_id)
            self._written.setdefault((token, doc_id), value.strip())
            self._order.setdefault(doc_id, max(self._order.values(), default=-1) + 1)
            return token

    def forget_document(self, doc_id: str) -> None:
        """As `SqlCipherVault.forget_document()`."""
        with self._lock:
            for token, documents in list(self._documents.items()):
                documents.discard(doc_id)
                self._written.pop((token, doc_id), None)
                if documents or self._made_by.get(token) != doc_id:
                    continue
                del self._documents[token], self._values[token], self._made_by[token]
                self._person_tokens.discard(token)
                self._by_key = {key: t for key, t in self._by_key.items() if t != token}
                for roles in self._persons.values():
                    for role in [r for r, t in roles.items() if t == token]:
                        del roles[role]
            self._order.pop(doc_id, None)

    def joined_in(self, doc_id: str) -> int:
        """As `SqlCipherVault.joined_in()`: names of a document an earlier document also named."""
        with self._lock:
            mine = self._order.get(doc_id)
            return sum(1 for token in self._person_tokens if doc_id in self._documents.get(token, ())
                       and any(self._order[d] < mine for d in self._documents[token] if d != doc_id))

    def restore(self, text: str) -> tuple[str, int, list[str]]:
        with self._lock:
            issued = {token: self._values[token] for token in tokens_in(text) if token in self._values}
            meant = values_meant(issued, [(token, doc_id, self._written.get((token, doc_id)), self._order[doc_id])
                                          for token in issued for doc_id in self._documents.get(token, ())])
            return restore_codes(text, meant.get)
