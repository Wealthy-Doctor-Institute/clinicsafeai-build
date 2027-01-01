"""What Restore names gives back names the person who was written there, whatever the names (F-06, F-07, F-14, F-19).

Three hundred invented notes of two to five people: a patient, relatives with and without a surname, doctors, sometimes a
second patient with a record number, and a visitor nobody introduces. Their names are drawn so that they clash: nicknames, one letter
apart, the same first name, the same surname. Each note goes through the rules alone and through a model beside them that
finds every name and calls everybody a patient or a person. The seed is fixed."""

import random
import re
from dataclasses import dataclass

import pytest

from deid.vault import TOKEN_RE, InMemoryTokenVault
from tests.support.engine_run import run_text
from tests.support.name_model import engine_that_finds

GIVEN = [("Christine", "Chris"), ("Christopher", "Chris"), ("Christina", "Chris"), ("Robert", "Rob"), ("Roberta", "Rob"), ("Daniel", "Dan"),
         ("Danielle", "Dan"), ("Alexander", "Alex"), ("Alexandra", "Alex"), ("Patrick", "Pat"), ("Maria", "Mari"), ("Mariana", "Maria"),
         ("Samuel", "Sam"), ("Samantha", "Sam"), ("Anna", "Ann"), ("Anne", "Ann"), ("Marta", "Mart"), ("Mario", "Mar")]
SURNAMES = ["Andersen", "Anderson", "Hansen", "Hanson", "Lee", "Leigh", "Gonzalez", "Gonzales", "Smith", "Smyth", "Keller", "Kellner"]
KIN = ["husband", "wife", "son", "daughter", "sister", "brother", "mother", "neighbor"]
NOTES = 300


@dataclass(frozen=True)
class Person:
    given: str
    nick: str
    surname: str
    role: str                # "patient", "doctor", "visitor" or a family word
    one_word: bool = False   # known by the first name alone

    @property
    def full(self) -> str:
        return self.given if self.one_word else f"{self.given} {self.surname}"


def drawn(rng: random.Random, role: str, patient: Person | None = None) -> Person:
    """A person; half of the relatives are called what the patient is called for short, or have the patient's first name."""
    given, nick = rng.choice(GIVEN)
    surname = patient.surname if patient and rng.random() < 0.5 else rng.choice(SURNAMES)
    if patient and role in KIN:
        given = rng.choice([given, patient.nick, patient.given, given])
        return Person(given, given, surname, role, one_word=rng.random() < 0.6)
    if role == "visitor" and given == patient.given:       # one letter from the one patient's name, and nothing says who: read as a slip
        return drawn(rng, role, patient)
    return Person(given, nick, surname, role)


def note(rng: random.Random) -> list[str | tuple[Person, str]]:
    """A note as pieces of text and mentions: (the person, the name as written). One husband, one son; and whoever writes
    "her son Alex" does not go on to call the patient Alex, unless that is the patient's own first name (then it is asked)."""
    patient = drawn(rng, "patient")
    people = [patient, *(drawn(rng, role, patient) for role in rng.sample([*KIN, "doctor", "visitor"], rng.randint(1, 4)))]
    out: list = ["Patient: ", (patient, patient.full), f" MRN {rng.randint(1000000, 9999999)}\n"]
    if rng.random() < 0.3:
        out += [(patient, rng.choice([patient.given, patient.nick])), " feels well.\n"]
    for p in people[1:]:
        if p.role in KIN:
            a, b = rng.choice([(f"Her {p.role} ", " drove her."), (f"{p.role.capitalize()}: ", ""), (f"Her {p.role}, ", ", called."),
                               (f"The {p.role} of the patient, ", ", called."), ("", f", her {p.role}, called.")])
        else:
            a, b = ("Seen by Dr. ", ".") if p.role == "doctor" else ("Spoke with ", " about the bill.")
        out += [a, (p, p.full), b + "\n"]
    if rng.random() < 0.3:
        other = Person(patient.given, patient.nick, rng.choice(SURNAMES), "patient")
        out += ["Patient: ", (other, other.full), f" MRN {rng.randint(1000000, 9999999)}\n"]
        people.append(other)
    called = {p.given for p in people}
    for _ in range(rng.randint(1, 5)):
        p = rng.choice(people)
        written = rng.choice([p.full, p.given] + ([p.nick] if p.nick not in called else []) + ([p.surname] if not p.one_word else []))
        out += [(p, written), rng.choice([" says she sleeps badly.\n", " agreed.\n", " will call.\n"])]
    return [*out[:-1], out[-1].rstrip()]


def owners(pieces, shared: str) -> list[tuple[Person, str, str]]:
    """(the person, the name as written, what stands in the shared text) of every mention."""
    pattern = "".join(re.escape(p) if isinstance(p, str) else r"(.+?)" for p in (re.sub(r"MRN \d+", "MRN 0", p) if isinstance(p, str) else p
                                                                                  for p in pieces))
    found = re.fullmatch(pattern, re.sub(r"\[MRN-\w{6}\]", "0", shared))
    assert found, shared
    return [(person, written, text) for (person, written), text in zip((p for p in pieces if not isinstance(p, str)), found.groups(), strict=True)]


def text_of(pieces) -> str:
    return "".join(p if isinstance(p, str) else p[1] for p in pieces)


def wrong(pieces, checked) -> list[tuple]:
    """The mentions that come back as somebody else. A name comes back as written or as the whole name of the same person."""
    out = []
    for person, written, text in owners(pieces, checked.shared):
        back = checked.vault.restore(text)[0]
        same = {written, person.full, f"{person.given} {person.surname}"}
        if back not in same and not (text.startswith("[PERSON]") or text.startswith("[PATIENT]")):          # a question, with no code yet
            out.append((written, back, person))
    return out


@pytest.mark.parametrize("as_type", [None, "PATIENT", "PERSON"])
def test_f07_every_name_comes_back_as_the_person_who_was_written_there(monkeypatch, as_type):
    rng, bad, asked = random.Random(20261231), [], 0
    for n in range(NOTES):
        pieces = note(rng)
        vault, text = InMemoryTokenVault(), text_of(pieces)
        names = {p[1] for p in pieces if not isinstance(p, str)}
        c = run_text(text, f"n{n}", vault, engine_that_finds(monkeypatch, vault, names, as_type) if as_type else None)
        bad += [(n, *w) for w in wrong(pieces, c)]
        asked += bool(c.asked)
        if as_type:                                                # every name was found: none may be left without a question
            assert not [w for _, w, t in owners(pieces, c.shared) if not TOKEN_RE.search(t) and not t.startswith("[")], c.shared
    assert not bad, f"{len(bad)} names of somebody else, first {bad[:3]}"
    assert asked <= NOTES // 3, asked


def test_f07_whole_names_come_back_letter_for_letter(monkeypatch):
    """Where every mention is a whole name, the note comes back exactly."""
    rng = random.Random(7)
    for n in range(100):
        pieces = [p if isinstance(p, str) else (p[0], p[0].full) for p in note(rng)]
        vault = InMemoryTokenVault()
        c = run_text(text_of(pieces), f"n{n}", vault, engine_that_finds(monkeypatch, vault, {p[1] for p in pieces if not isinstance(p, str)}))
        if not c.asked:
            assert c.restored() == text_of(pieces)
