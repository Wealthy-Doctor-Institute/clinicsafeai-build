"""The same text in another writing gives the same result (F-03, F-12): accents as one character or two, spaces that do
not break, straight and curly apostrophes, full-width digits, Windows line ends. Invented data only."""

from __future__ import annotations

import re
import unicodedata
from types import SimpleNamespace

import pytest

from app.engine.service import EngineService
from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.pipeline import DeidConfig, Deidentifier, normalize_text
from deid.vault import InMemoryTokenVault
from tests.support.engine_run import run_table

LINES = (
    "Patient: María Muñoz, seen today.\nMuñoz reports no pain.",
    "Patient: Sean O'Brien\nO'Brien returned today.",
    "Dr. Zoë D'Angelo reviewed the labs.\nD'Angelo agrees.",
    "Her daughter Chloé Núñez drove her in.",
    "Patient: François Lefèvre, Jr.",
    "Mother: Renée D'Souza, phone 415-555-0199",
    "Patient: Nguyễn Thị Hương",
    "Emergency contact: Siân O'Neill-Hughes (wife) 212-555-0177",
    "Seen on March 4, 2021 by Dr. Jürgen Müller, MD.",
    "Patient: José Peña\nPEÑA, JOSÉ was called twice.",
    "Referred by Dr. Anaïs Béranger at St. Mary's Hospital.",
    "Address: 14 O'Connell Street, Springfield, IL 62704",
    "Lives at 221 Peña Street, Denver, CO 80249",
    "MRN: 4482913",
    "Medical record number 00-448-2913 was merged.",
    "Phone: (617) 555-0142",
    "Fax: 212.555.0188, call before 5 pm.",
    "DOB: 03/04/1961",
    "Admitted 2021-03-04, discharged 2021-03-09.",
    "SSN: 123-45-6789",
    "Email: r.dsouza@example.org",
    "Account number: 99882731",
    "The patient is 93 years old and lives alone.",
    "Patient's mother can't sleep; it's 5 mg at night.",
    "BP 120/80, HR 72; Crohn's disease, Sjögren's syndrome; HbA1c 7.2%.",
)
WIDE = str.maketrans("0123456789", "０１２３４５６７８９")
VARIANTS = {
    "two-part accents": lambda t: unicodedata.normalize("NFD", t),
    "non-breaking spaces": lambda t: t.replace(" ", "\u00a0"),
    "narrow spaces": lambda t: t.replace(" ", "\u202f"),
    "curly apostrophes": lambda t: t.replace("'", "’"),
    "full-width digits": lambda t: t.translate(WIDE),
    "Windows line ends": lambda t: t.replace("\n", "\r\n"),
    "non-breaking hyphens": lambda t: t.replace("-", "\u2011"),
    "all at once": lambda t: unicodedata.normalize("NFD", t.replace("'", "’").replace(" ", "\u00a0").replace("\n", "\r\n")).translate(WIDE),
}


def plain(text: str) -> str:
    """The test's own way back from a variant, so the engine's folding is not judged by itself."""
    for written, usual in (("\r\n", "\n"), ("\u00a0", " "), ("\u202f", " "), ("’", "'"), ("\u2011", "-")):
        text = text.replace(written, usual)
    return unicodedata.normalize("NFC", text).translate({ord(w): d for d, w in zip("0123456789", "０１２３４５６７８９")})


def check(text: str, vault=None, lists=None):
    """(engine, document, result) of one unit that holds exactly `text`."""
    engine = ClinicPrivacyEngine(vault=vault or InMemoryTokenVault(), engines=("rules",), verify_engines=())
    if lists:
        engine.set_word_lists(*lists)
    doc = CanonicalDocument("a", "txt", "0" * 64, [ContentUnit("u1", text, Locator("text", paragraph=0))])
    return engine, doc, engine.process_document(doc)


def items(text: str, result) -> list[tuple[str, str, str]]:
    return [(f.category, f.status, plain(text[f.start:f.end])) for f in sorted(result.findings, key=lambda f: f.start)]


def rebuilt(text: str, result) -> str:
    """The source with each item's place taken by its replacement, every other character as the file wrote it."""
    out, at = [], 0
    for f in sorted(result.findings, key=lambda f: f.start):
        out += [text[at:f.start], f.replacement or text[f.start:f.end]]
        at = f.end
    return "".join(out) + text[at:]


@pytest.fixture(scope="module")
def usual():
    return {line: items(line, check(line)[2]) for line in LINES}


def test_the_plain_lines_hold_what_they_should(usual):
    assert sum(len(found) for found in usual.values()) >= 30
    found = {value for line in usual.values() for _, _, value in line}
    assert {"María Muñoz", "Muñoz", "Sean O'Brien", "O'Brien", "4482913", "123-45-6789"} <= found
    assert not usual[LINES[-1]] and not usual[LINES[-2]]


@pytest.mark.parametrize("name", VARIANTS)
def test_every_writing_gives_the_same_items_and_keeps_the_rest_as_written(name, usual):
    for line in LINES:
        text = VARIANTS[name](line)
        _, _, result = check(text)
        assert items(text, result) == usual[line], text
        assert result.redacted_units["u1"] == rebuilt(text, result), text


@pytest.mark.parametrize("first", "'’")
@pytest.mark.parametrize("later", "'’")
def test_a_name_with_an_apostrophe_is_followed_in_every_writing(first, later):
    for surname in ("O{}Brien", "D{}Angelo", "N{}Diaye"):
        text = f"Patient: Sean {surname.format(first)}\n{surname.format(later)} returned today."
        _, _, result = check(text)
        shared = result.redacted_units["u1"]
        assert surname.format(later) not in shared and shared.endswith(" returned today."), text
        assert len(set(re.findall(r"\[PATIENT-\w{6}\]", shared))) == 1, text


def test_one_address_in_two_writings_has_one_code():
    _, _, result = check("Address: 14 O’Connell Street\nAddress: 14 O'Connell Street")
    codes = re.findall(r"\[STREET-\w{6}\]", result.redacted_units["u1"])
    assert len(codes) == 2 and len(set(codes)) == 1


@pytest.mark.parametrize("name", ["Sean O’Brien", "O’Brien, Sean", unicodedata.normalize("NFD", "María Muñoz"), "Zoë D'Angelo"])
def test_a_name_is_given_back_as_the_file_wrote_it(name):
    vault = InMemoryTokenVault()
    _, _, result = check(f"Patient: {name}", vault)
    back = vault.restore(result.redacted_units["u1"])[0]
    surname = name.split(",")[0] if "," in name else name.split()[-1]
    assert surname in back and name not in result.redacted_units["u1"]


@pytest.mark.parametrize("category, value, line", [
    ("STREET", "14 O’Connell Street", "Address: {}"), ("PATIENT", "Sean O’Brien", "Patient: {}"), ("MRN", "4482913", "MRN: ４４８２９１３")])
def test_a_value_an_earlier_version_stored_keeps_its_code(category, value, line):
    vault = InMemoryTokenVault()
    code = vault.token_for(category, value, "older")
    _, _, result = check(line.format(value), vault)
    assert code in result.redacted_units["u1"]


@pytest.mark.parametrize("listed, written", [("Café d’Or", "Café d'Or"), ("Café d'Or", unicodedata.normalize("NFD", "Café d’Or"))])
def test_a_word_of_the_clinics_lists_is_known_in_every_writing(listed, written):
    engine, _, result = check(f"Lunch at {written} went well.", lists=([(listed, "ORGANIZATION")], []))
    assert written not in result.redacted_units["u1"] and "[ORGANIZATION-" in result.redacted_units["u1"]
    assert engine.list_hits("a") == {(listed.lower(), "replace")}            # the list's own key, so the vault keeps it


def test_a_word_shown_by_the_clinics_list_is_shown_as_written():
    engine, _, result = check("Dr. Sean O’Brien called.", lists=([], ["Sean O'Brien"]))
    assert result.redacted_units["u1"] == "Dr. Sean O’Brien called."
    assert engine.list_hits("a") == {("sean o'brien", "keep")}


def test_a_word_an_earlier_version_kept_on_both_lists_in_two_writings_is_replaced():
    _, _, result = check("Lunch at Café d'Or.", lists=([("Café d’Or", "ORGANIZATION")], ["Café d'Or"]))
    assert "[ORGANIZATION-" in result.redacted_units["u1"]


def test_marked_everywhere_means_in_every_writing():
    text = unicodedata.normalize("NFD", "Zörblat’s ward. ") + "Zörblat's ward again."
    _, doc, result = check(text)
    job = SimpleNamespace(doc=doc, result=result)
    end = text.index(" ward")
    places = EngineService._same_words(job, text[:end], [("u1", 0, end)])
    assert [text[a:b] for _, a, b in places] == ["Zörblat's"]


def test_what_the_reviewer_marks_or_keeps_is_whole_and_as_written():
    text = unicodedata.normalize("NFD", "Sjögren’s clinic, room of Zoë")
    engine, doc, result = check(text)
    at = text.index("Zoe")
    result = engine.add_finding(doc, result, "u1", at, at + 3, "PERSON")             # the hand stops before the two dots
    mark = result.findings[-1]
    assert (mark.start, mark.end) == (at, len(text))
    assert result.redacted_units["u1"] == text[:at] + mark.replacement
    text = unicodedata.normalize("NFD", "Patient: Zoë O’Brien")
    engine, _, result = check(text)
    kept = engine.apply_decision(result, result.findings[0].finding_id, "keep")
    assert kept.redacted_units["u1"] == text


def test_the_command_line_shares_the_text_as_written_too():
    text = unicodedata.normalize("NFD", "Patient: Sean O’Brien\nSjögren’s syndrome, flare-up\u00a0today.")
    result = Deidentifier(DeidConfig(engines=("rules",), secret="k" * 40)).process(text)
    assert "Brien" not in result.text and result.text.endswith(text.partition("\n")[2])


def test_invisible_characters_still_never_reach_the_shared_text():
    text = "Plan: rest\u200b and flu\u00adids\U000e0041 for Mun\u200b\u0303oz’s cold."
    _, _, result = check(text)
    assert not re.search("[\u200b\u00ad\U000e0041]", result.redacted_units["u1"])
    assert "fluids for" in result.redacted_units["u1"]


@pytest.mark.parametrize("name", VARIANTS)
def test_a_table_is_read_by_its_column_names_in_every_writing(name):
    rows = [["Patient's name", "Teléfono", "Date of birth", "Status"], ["o'brien sean", "5550142", "3 4 61", "Open"],
            ["muñoz maría", "5550177", "4 5 72", "Closed"], ["d'angelo zoë", "5550188", "5 6 83", "Open"]]

    def found(table: list[list[str]]) -> list[tuple[str, str, str]]:
        done = run_table(table)
        texts = {u.unit_id: u.text for u in done.doc.units}
        return [(f.category, f.status, plain(texts[f.unit_id][f.start:f.end])) for f in done.result.findings]

    assert len(found(rows)) == 9
    assert found([[VARIANTS[name](cell) for cell in row] for row in rows]) == found(rows)


def test_a_table_cell_with_quotes_or_a_wide_comma_is_still_one_cell_of_the_download():
    rows = [["Patient’s name", "MRN", "Status", "Note"]] + [
        [f"{n} O’Brien", str(4482913 + i), "“Open”", "“Rest，fluids” as told"] for i, n in enumerate(("Sean", "Maeve", "Nora", "Liam"))]
    usual_rows = [[plain(c).replace("“", "'").replace("”", "'").replace("，", ";") for c in row] for row in rows]
    for table in (rows, usual_rows):
        done = run_table(table)
        assert "Brien" not in done.shared and "448291" not in done.shared
    assert "“Rest，fluids” as told" in run_table(rows).shared
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    done = run_table(rows, vault=engine.vault, engine=engine)
    table = {(u.locator.row or 0, u.locator.col): done.result.redacted_units[u.unit_id] for u in done.doc.units}
    data = "\r\n".join(",".join(table[r, c] for c in range(4)) for r in range(5))
    assert engine.rescan_export(data.encode(), done.result) == []
    leak = data + "\r\nx,1,“Open”,Patient: Mari\u0301a Mun\u0303oz"
    found = engine.rescan_export(leak.encode(), done.result)
    assert [leak[f.start:f.end] for f in found] == ["Mari\u0301a Mun\u0303oz"]


def test_the_plain_form():
    assert normalize_text("Mari\u0301a\u00a0O’Brien ５‑٣ “x” 1\u0336\r\n")[0] == 'María O\'Brien 5-3 "x" 1\n'
    assert normalize_text("Ade\u0301ko\u0323\u0301la\u0301")[0] == "Adékọlá"     # no letter has both marks of the third one
    assert normalize_text("한")[0] == "한" and normalize_text("\u1112\u1161\u11ab")[0] == "한"
