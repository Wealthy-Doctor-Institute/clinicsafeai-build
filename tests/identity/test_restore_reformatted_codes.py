"""F-21: a code an assistant wrote another way is that code: restored when it is held here, listed when it is not, never passed
over (plan 4.3). Invented data only."""
import csv
import io
import json
import zipfile

import pytest

from contracts import TOKENIZED_CATEGORIES
from contracts.codes import restore_codes
from deid.vault import InMemoryTokenVault
from documents.restore import FileRestore

CODES = ["PATIENT-976RH2", "HEALTH_PLAN-7K3Q9F", "MRN-0A1B2C", "ID-Z9XW4D", "STREET-22222A"]
NAME = 'Maria "Mia" Gonzalez, Jr.'
# What is written -> what stands there once the code is restored.
WRITTEN = {
    "[{c}]": "{v}", "\\[{c}\\]": "{v}", "[**{c}**]": "{v}", "**[{c}]**": "**{v}**", "[*{c}*]": "{v}", "[__{c}__]": "{v}", "[`{c}`]": "{v}", "`[{c}]`": "`{v}`",
    "{c}": "{v}", "**{c}**": "**{v}**", "({c})": "({v})", "{c}'s": "{v}'s", "{c}.": "{v}.", "[[{c}]]": "[{v}]", "[{c}](note)": "{v}(note)",
    "\uff3b{c}\uff3d": "{v}", "\u3010{c}\u3011": "{v}", "[ {c} ]": "{v}", "[\u00a0{c}\u00a0]": "{v}", "[{c}\u200b]": "{v}", "<{c}>": "<{v}>",
}
DASHES = ["-", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212", "\uff0d", " - ", "\u00a0\u2011\u00a0", "\\-", "-\u200b", "\u00ad-", " ", "_", ": "]
ORDINARY = ["PATIENT-CENTERED CARE", "patient-focused", "Patient-driven plan", "Order ID-123456 was sent.", "[see-below1]", "[COVID-19test]", "patient 2 weeks later",
            "Patient - stable. MRN - pending.", "email-address", "Device-related infection", "[patient denies]", "[patient-reported outcomes]", "PHONE: 555-0182",
            "Patient denies pain.", "ID 123456", "| PATIENT | MRN |\n|---------|-----|", "the patient\n123abc", "[hospital-acquired pneumonia]"]


def value_of(token):
    return NAME if token.strip("[]") in CODES else None


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("form", WRITTEN)
def test_f21_every_way_to_write_a_held_code_is_restored(form, code):
    for dash in DASHES:
        for cased in (str, str.lower, str.title):
            written = cased(code).replace("-", dash)
            line = f"Plan for {form.format(c=written)} today"
            assert restore_codes(line, value_of) == (f"Plan for {WRITTEN[form].format(v=NAME)} today", 1, []), line


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("form", WRITTEN)
def test_f21_a_code_that_is_not_held_is_left_and_listed_once(form, code):
    for dash in DASHES:
        line = f"Plan for {form.format(c=code.replace('-', dash))} and again {form.format(c=code.replace('-', dash))} today"
        text, restored, left = restore_codes(line, lambda token: None)
        assert (text, restored, len(left)) == (line, 0, 1) and code[-6:] in left[0], line


def test_f21_the_two_words_of_a_type_may_be_written_apart():
    for kind in ("HEALTH PLAN", "HEALTH-PLAN", "HEALTH\\_PLAN", "health plan"):
        for form in ("[{}-7K3Q9F]", "\\[{}-7K3Q9F\\]", "{}-7K3Q9F"):
            assert restore_codes(form.format(kind), value_of) == (NAME, 1, []), (kind, form)


@pytest.mark.parametrize("line", ORDINARY)
def test_f21_ordinary_text_is_left_alone_and_not_listed(line):
    assert restore_codes(line, lambda token: None) == (line, 0, [])


def test_f21_a_word_that_is_also_a_code_is_listed_not_replaced_and_what_lost_a_bracket_too():
    held = lambda token: NAME                                                                              # noqa: E731 - every code is held
    for word in ("PATIENT-CENTER", "patient-center", "[PATIENT-976RH2 is well", "see PATIENT-976RH2]", "[PATIENT-976RH2, MRN-0A1B2C]"):
        text, restored, left = restore_codes(word, held)
        assert (text, restored) == (word, 0) and left, word


def test_f21_two_types_in_a_row_hide_no_code():
    assert restore_codes("PATIENT MRN-0A1B2C and PATIENT PATIENT-976RH2", value_of) == (f"PATIENT {NAME} and PATIENT {NAME}", 2, [])


@pytest.mark.parametrize("kind", sorted(TOKENIZED_CATEGORIES))
def test_f21_codes_of_every_type_come_back_from_the_vault(kind):
    vault = InMemoryTokenVault()
    for n in range(40):
        token = vault.token_for(kind, f"Value {n}", "d")
        for form in ("\\[{}\\]", "[**{}**]", "{}"):
            text, restored, left = vault.restore(form.format(token[1:-1].replace("-", "\u2011")))
            word_or_number = form == "{}" and (token[-7:-1].isalpha() or token[-7:-1].isdigit())
            assert (restored, len(left)) == ((0, 1) if word_or_number else (1, 0))
            assert word_or_number or text == f"Value {n}"


# -- in files ------------------------------------------------------------------------------------------------------------
HELD = ["\\[PATIENT-976RH2\\]", "[PATIENT\u2011976RH2]", "[**PATIENT-976RH2**]", "[patient-976rh2]", "PATIENT-976RH2"]
LOST = "[PATIENT\u2011ABC123]"


def _file(data: bytes, kind: str) -> tuple[bytes, int, list[str]]:
    return FileRestore().restore(data, kind, value_of)


@pytest.mark.parametrize("kind", ["txt", "md", "csv", "json"])
def test_f21_text_files_restore_and_list_rewritten_codes(kind):
    lines = [*HELD, LOST]
    if kind == "csv":
        out = io.StringIO()
        csv.writer(out).writerows([line, "x"] for line in lines)
        back, restored, unknown = _file(out.getvalue().encode(), kind)
        assert [row[0] for row in csv.reader(io.StringIO(back.decode()))] == [NAME] * 5 + [LOST]
    elif kind == "json":
        for ascii_only in (True, False):                          # "\u2011" can stand there as an escape
            back, restored, unknown = _file(json.dumps({"a": lines, "b": "C:\\new\\[x]"}, ensure_ascii=ascii_only).encode(), kind)
            assert json.loads(back) == {"a": [NAME] * 5 + [LOST], "b": "C:\\new\\[x]"}
    else:
        back, restored, unknown = _file("\n".join(lines).encode(), kind)
        assert back.decode().split("\n") == [NAME] * 5 + [LOST]
    assert (restored, unknown) == (5, [LOST])


def test_f21_word_files_restore_codes_cut_by_runs_hyphen_tags_and_entities():
    runs = lambda *texts: "".join(f'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{t}</w:t></w:r>' for t in texts)          # noqa: E731
    cases = [runs("See PATIENT", "-976", "RH2 now"), runs("\\[PATI", "ENT&#x2011;976RH2\\]"), runs("**[PATIENT-976RH2]**"),
             "<w:r><w:t>[PATIENT</w:t><w:noBreakHyphen/><w:t>976RH2]</w:t></w:r>", "<w:r><w:t>PATIENT-976RH2</w:t><w:br/><w:t>Next</w:t></w:r>",
             "<w:r><w:t>[PATIENT-97</w:t></w:r><w:ins><w:r><w:t>6RH2] is well</w:t></w:r></w:ins>"]                 # half of it a tracked change
    lost = runs("[PATIENT-ABC", "123] and R&amp;D")
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as out:
        out.writestr("word/document.xml", '<w:document xmlns:w="w"><w:body>' + "".join(f"<w:p>{c}</w:p>" for c in [*cases, lost]) + "</w:body></w:document>")
        out.writestr("word/_rels/document.xml.rels", '<R><Relationship Target="mailto:[PATIENT-976RH2]?a=1&amp;b=2"/><B name="PATIENT-976RH2"/></R>')
    back, restored, unknown = _file(package.getvalue(), "docx")
    with zipfile.ZipFile(io.BytesIO(back)) as parts:
        xml, links = (parts.read(f"word/{n}").decode() for n in ("document.xml", "_rels/document.xml.rels"))
    from xml.etree import ElementTree as ET
    said = ["".join("\n" if e.tag.endswith("br") else e.text or "" for e in p.iter()) for p in ET.fromstring(xml).iter("{w}p")]
    assert said == [f"See {NAME} now", NAME, f"**{NAME}**", NAME, f"{NAME}\nNext", f"{NAME} is well", "[PATIENT-ABC123] and R&D"]
    assert lost in xml and xml.count("<w:b/>") == 8                                                       # what is left is not touched
    assert ET.fromstring(links)[0].get("Target") == f"mailto:{NAME}?a=1&b=2" and ET.fromstring(links)[1].get("name") == "PATIENT-976RH2"
    assert restored == 7 and sorted(unknown) == ["PATIENT-976RH2", "[PATIENT-ABC123]"]
