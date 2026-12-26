"""The name index finds a name by lookup, not by comparing it with every other (NFR-002, D-58)."""

import time

from faker import Faker

from deid.names import NameIndex


def test_nfr_002_a_list_of_thousands_of_names_is_indexed_at_once():
    fake = Faker("en_US")
    fake.seed_instance(9)
    names = [fake.name() for _ in range(3000)]
    began = time.perf_counter()
    index = NameIndex()
    for name in names:
        index.add("PATIENT", name)
    for name in names:
        index.owner("PATIENT", name)
    assert time.perf_counter() - began < 10          # 54 s for the first half alone before


def test_d16_every_way_a_name_is_written_still_finds_its_person():
    index = NameIndex()
    for category, name in (("PATIENT", "Maria L. Gonzalez"), ("DOCTOR", "Jürgen Müller"), ("PERSON", "Mary Ann Whitfield"),
                           ("PERSON", "Tom Ellis Sr."), ("PERSON", "Tom Ellis Jr.")):
        index.add(category, name)

    def who(value: str, category: str = "PERSON"):
        key = index.owner(category, value)
        return key and index.resolve(key)[1]

    assert who("Gonzalez, Maria") == who("Maria") == who("Gonzalez") == who("Maira Gonzales") == "Maria L. Gonzalez"
    assert who("M. Gonzalez") == who("M.G.") == who("MLG") == "Maria L. Gonzalez"
    assert who("Juergen Mueller", "DOCTOR") == who("Muller", "DOCTOR") == "Jürgen Müller"
    assert who("Mary Ann") == who("Ann Whitfield") == who("Mary Whitfield") == "Mary Ann Whitfield"
    assert who("Tom Ellis") is None and who("Tom Ellis Jr.") == "Tom Ellis Jr."
    assert who("Mario Gonzalez") is None             # another person, not a slip


def test_d16_a_name_made_of_particles_only_is_a_name():
    index = NameIndex()
    for name in ("Van Le", "Al De La", "Le La"):
        index.add("PATIENT", name)
    assert index.resolve(index.owner("PERSON", "V.L."))[1] == "Van Le"
    assert index.resolve(index.owner("PERSON", "Le, Van"))[1] == "Van Le"
