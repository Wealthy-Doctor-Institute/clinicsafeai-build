"""Runs text or a table through the engine as the app does: rules only by default, no model, no second check."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents.csv_adapter import CsvAdapter
from documents.txt_adapter import TxtAdapter


@dataclass(frozen=True)
class Checked:
    """What the engine made of a file."""

    gate: str                     # PASS, REVIEW or BLOCK
    shared: str                   # the text of every unit as it would be shared, a line each
    asked: tuple[str, ...]        # the words the reviewer is asked about
    result: object
    doc: object
    vault: InMemoryTokenVault

    def silent(self, word: str) -> bool:
        """Whether `word` is shared as it is and nobody is asked about it: a leak."""
        return word in self.shared and not any(word in a or a in word for a in self.asked)

    def restored(self) -> str:
        return self.vault.restore(self.shared)[0]


def _checked(doc, vault, engine) -> Checked:
    vault = vault or InMemoryTokenVault()
    engine = engine or ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    texts = {u.unit_id: u.text for u in doc.units}
    asked = tuple(texts[f.unit_id][f.start:f.end] for f in result.findings if f.status == "review")
    return Checked(getattr(result.gate, "value", result.gate), "\n".join(result.redacted_units.values()), asked, result, doc, vault)


def run_text(text: str, name: str = "a", vault=None, engine=None) -> Checked:
    """A text file. Give `vault` to check several files against one store of names, `engine` for the real models."""
    return _checked(TxtAdapter().read(text.encode(), name), vault, engine)


def run_table(rows: list[list[str]], name: str = "a", vault=None, engine=None) -> Checked:
    """A CSV file with these rows; the first is the header."""
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return _checked(CsvAdapter().read(out.getvalue().encode(), name), vault, engine)
