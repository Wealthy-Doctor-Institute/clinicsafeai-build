"""Transformation operators applied to detected PHI spans.

Modes
-----
tag          Replace every identifier with its entity label, e.g. "[PATIENT]".
tokenize     Product default (R4.2). Linkable identifiers become random vault tokens, e.g.
             "[PATIENT-7K3Q9F]"; dates, ages and ZIP codes get the Safe Harbor generalizations.
safe_harbor  Tag identifiers and apply the Safe Harbor generalizations that the rule
             permits: dates -> year only, ZIP -> first three digits (000 for restricted
             ZIP3 areas), ages over 89 -> "90+", ages 89 and under and states retained.
surrogate    Research builds only (set DEID_RESEARCH_BUILD=1; decision D-3). Replace
             identifiers with realistic, consistent surrogates. Dates are shifted
             by one offset per patient group so intervals are preserved. Shifted dates
             are NOT Safe Harbor compliant (Safe Harbor removes all date elements except
             year); this mode requires an Expert Determination before external release.

Surrogates are deterministic per (secret key, entity type, normalized original value),
so the same patient name maps to the same surrogate across a batch.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import random
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property
from typing import TYPE_CHECKING

from contracts import TOKENIZED_CATEGORIES

from .taxonomy import RESTRICTED_ZIP3, SAFE_HARBOR_PERMITTED

if TYPE_CHECKING:
    from faker import Faker

MODES = ("safe_harbor", "tokenize", "tag")
RESEARCH_MODES = ("surrogate",)      # excluded from product builds (R4.2, decision D-3)


def research_build() -> bool:
    return os.getenv("DEID_RESEARCH_BUILD") == "1"

# strptime format, has_year flag. Order matters: more specific first.
_DATE_FORMATS: list[tuple[str, bool]] = [
    ("%m/%d/%Y", True), ("%m-%d-%Y", True), ("%m/%d/%y", True), ("%m-%d-%y", True),
    ("%Y-%m-%d", True), ("%B %d, %Y", True), ("%b %d, %Y", True), ("%b. %d, %Y", True),
    ("%B %d %Y", True), ("%b %d %Y", True), ("%d %B %Y", True), ("%d %b %Y", True),
    ("%B %Y", True), ("%b %Y", True), ("%B, %Y", True),
    ("%B %d", False), ("%b %d", False), ("%b. %d", False), ("%m/%d", False),
]
_ORDINAL = re.compile(r"(\d)(st|nd|rd|th)\b")
_YEAR = re.compile(r"\b(18|19|20)\d{2}\b")


@dataclass
class Replacement:
    start: int          # offset in the source text
    end: int
    entity: str
    new_text: str
    action: str         # "tag" | "generalize" | "token" | "surrogate" | "keep"


class Transformer:
    def __init__(self, mode: str, secret: str, date_shift_range: tuple[int, int] = (-365, -30), vault=None):
        if mode not in MODES and not (mode in RESEARCH_MODES and research_build()):
            raise ValueError(f"mode must be one of {MODES}")
        if mode == "tokenize" and vault is None:
            raise ValueError("tokenize mode needs a token vault")
        self.mode = mode
        self.vault = vault               # contracts.TokenVault; used by tokenize mode only
        self.secret = secret.encode()
        self.date_shift_range = date_shift_range

    @cached_property
    def _fake(self) -> Faker:
        """The library of invented values, for the research-only surrogate mode: no other mode loads it."""
        from faker import Faker

        return Faker("en_US")

    # -- helpers ---------------------------------------------------------------
    def _digest(self, *parts: str) -> int:
        msg = "\x1f".join(parts).encode()
        return int.from_bytes(hmac.new(self.secret, msg, hashlib.sha256).digest()[:8], "big")

    def fingerprint(self, entity: str, value: str) -> str:
        """Keyed, non-reversible fingerprint for audit logs (never released with data)."""
        return format(self._digest("fp", entity, _norm(value)), "016x")[:12]

    def _rng(self, entity: str, value: str) -> random.Random:
        return random.Random(self._digest(entity, _norm(value)))

    def _faker(self, entity: str, value: str) -> Faker:
        self._fake.seed_instance(self._digest(entity, _norm(value)))
        return self._fake

    def _name(self, value: str) -> str:
        """Token-consistent name surrogate. Each first or last name token is mapped
        independently, so "Maria L. Gonzalez", "Ms. Gonzalez" and "Gonzalez, Maria" all
        receive the same surrogate surname within a key."""
        if "," in value:
            last, _, rest = value.partition(",")
            firsts = rest.split()
            last_tok = last.strip()
        else:
            toks = value.split()
            last_tok, firsts = toks[-1], toks[:-1]
        sur_last = self._faker("last", last_tok).last_name()
        parts = []
        for t in firsts:
            if re.fullmatch(r"[A-Z]\.?", t):
                parts.append(chr(65 + self._digest("initial", t) % 26) + ".")
            else:
                parts.append(self._faker("first", t).first_name())
        if "," in value:
            return f"{sur_last}, {' '.join(parts)}".strip().rstrip(",")
        return " ".join(parts + [sur_last])

    def date_shift_days(self, group_id: str) -> int:
        lo, hi = self.date_shift_range
        return lo + self._digest("dateshift", group_id) % (hi - lo + 1)

    # -- public ----------------------------------------------------------------
    def replace(self, entity: str, value: str, group_id: str, doc_has_age_over_89: bool,
                doc_id: str | None = None) -> Replacement:
        """Return the replacement for one span (offsets filled in by the caller)."""
        if entity == "AGE":
            return self._age(value)
        if self.mode == "tag":
            return Replacement(0, 0, entity, f"[{entity}]", "tag")
        if self.mode == "safe_harbor":
            return self._safe_harbor(entity, value, doc_has_age_over_89)
        if self.mode == "tokenize":
            if entity in TOKENIZED_CATEGORIES:
                # Random token from the vault; never computed from the value (SEC-5).
                return Replacement(0, 0, entity, self.vault.token_for(entity, value, doc_id or group_id), "token")
            return self._safe_harbor(entity, value, doc_has_age_over_89)
        return self._surrogate(entity, value, group_id)

    # -- ages ------------------------------------------------------------------
    def _age(self, value: str) -> Replacement:
        n = _first_int(value)
        if n is not None and n <= 89:
            return Replacement(0, 0, "AGE", value, "keep")
        if n is None and self.mode != "surrogate":
            return Replacement(0, 0, "AGE", "[AGE]", "tag")
        return Replacement(0, 0, "AGE", "90+", "generalize")

    # -- safe harbor -----------------------------------------------------------
    def _safe_harbor(self, entity: str, value: str, age_over_89: bool) -> Replacement:
        if entity in SAFE_HARBOR_PERMITTED:
            return Replacement(0, 0, entity, value, "keep")
        if entity == "DATE":
            m = _YEAR.search(value)
            # A year more than 89 years back shows an age over 89 by itself ("DOB: 1930"), whether or
            # not the note states the age (QA-002).
            if m and not age_over_89 and int(m.group(0)) >= date.today().year - 89:
                return Replacement(0, 0, entity, m.group(0), "generalize")
            # Year is withheld when the note documents an age over 89, because the
            # year may be "indicative of such age" (164.514(b)(2)(i)(C)).
            return Replacement(0, 0, entity, "[DATE]", "tag")
        if entity == "ZIP":
            digits = re.sub(r"\D", "", value)
            if len(digits) >= 5:
                z3 = digits[:3]
                z3 = "000" if z3 in RESTRICTED_ZIP3 else z3
                return Replacement(0, 0, entity, f"{z3}**", "generalize")
        return Replacement(0, 0, entity, f"[{entity}]", "tag")

    # -- surrogates ------------------------------------------------------------
    def _surrogate(self, entity: str, value: str, group_id: str) -> Replacement:
        if entity in {"STATE", "COUNTRY", "PROFESSION"}:
            return Replacement(0, 0, entity, value, "keep")
        if entity == "DATE":
            shifted = shift_date(value, self.date_shift_days(group_id))
            return Replacement(0, 0, entity, shifted or "[DATE]", "surrogate" if shifted else "tag")
        f = self._faker(entity, value)
        rng = self._rng(entity, value)
        if entity in {"PATIENT", "PERSON", "DOCTOR"}:
            new = self._name(value)
        elif entity == "PHONE" or entity == "FAX":
            new = f"{rng.randint(201, 989)}-555-01{rng.randint(0, 99):02d}"  # 555-01xx is fictitious
        elif entity == "EMAIL":
            new = f"{f.user_name()}@example.org"
        elif entity == "URL":
            new = f"https://example.org/{f.slug()}"
        elif entity == "IP":
            new = f"192.0.2.{rng.randint(1, 254)}"  # TEST-NET-1, RFC 5737
        elif entity == "STREET":
            new = f.street_address()
        elif entity in {"CITY", "LOCATION"}:
            new = f.city()
        elif entity == "ZIP":
            new = f"{rng.randint(10000, 99999)}"
        elif entity == "HOSPITAL":
            new = f"{f.last_name()} {rng.choice(['Medical Center', 'Clinic', 'Hospital', 'Health'])}"
        elif entity == "ORGANIZATION":
            new = f.company()
        elif entity == "USERNAME":
            new = f.user_name()
        else:  # SSN, MRN, HEALTH_PLAN, ACCOUNT, LICENSE, VEHICLE, DEVICE, ID, BIOMETRIC
            new = _match_id_shape(value, rng)
        return Replacement(0, 0, entity, new, "surrogate")


# ---------------------------------------------------------------------------


def _norm(v: str) -> str:
    return re.sub(r"[\W_]+", " ", v).strip().lower()


def _first_int(v: str) -> int | None:
    m = re.search(r"\d{1,3}", v)
    return int(m.group(0)) if m else None


def _match_id_shape(original: str, rng: random.Random) -> str:
    out = []
    for ch in original:
        if ch.isdigit():
            out.append(str(rng.randint(0, 9)))
        elif ch.isalpha():
            c = chr(rng.randint(65, 90))
            out.append(c if ch.isupper() else c.lower())
        else:
            out.append(ch)
    return "".join(out)


def shift_date(value: str, days: int) -> str | None:
    """Shift a date string by `days`, preserving its textual format. None if unparseable."""
    clean = _ORDINAL.sub(r"\1", value.strip()).replace(",", ", ").replace("  ", " ")
    clean = re.sub(r"\s+,", ",", clean)
    for fmt, has_year in _DATE_FORMATS:
        try:
            probe = clean if has_year else f"{clean} 2000"
            dt = datetime.strptime(probe, fmt if has_year else f"{fmt} %Y")
        except ValueError:
            continue
        if fmt in ("%B %Y", "%b %Y", "%B, %Y"):
            d = date(dt.year, dt.month, 15) + timedelta(days=days)
            return d.strftime(fmt)
        d = dt.date() + timedelta(days=days)
        out = d.strftime(fmt)
        if fmt.startswith("%m"):
            comps = re.match(r"\s*(\d{1,2})[/-](\d{1,2})", value)
            padded = comps and any(c.startswith("0") for c in comps.groups())
            if comps and not padded and any(len(c) == 1 for c in comps.groups()):
                out = re.sub(r"\b0(\d)", r"\1", out)    # keep the source's non-padded style
        elif "%B %d" in fmt or "%b %d" in fmt or "%b. %d" in fmt:
            out = re.sub(r" 0(\d)", r" \1", out)
        return out
    return None
