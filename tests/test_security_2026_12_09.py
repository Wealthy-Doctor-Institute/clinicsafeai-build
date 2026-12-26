"""Security checks of 2026-12-09 (SEC-1, SEC-3, SEC-10): found by tracing every file write, subprocess and
network call through the whole workflow, by hostile files, and by probing every route. Synthetic data only.

- Presidio's URL recognizer takes about 1 ms for each character of a long run such as "a.a.a.": an
  80 KB file kept the engine busy for over two minutes, and the 1,000,000-character limit allowed far
  more. It is replaced by one that takes linear time and finds the same addresses.
- presidio-analyzer and Pillow print document text in their DEBUG records ("Context list is: ...",
  a picture's Artist tag). Nothing turns DEBUG on today; the loggers are set so that nothing ever can.
"""
import logging
import time

import sys

import pytest

from deid.pipeline import DeidConfig, Deidentifier
from deid.recognizers import SafeUrlRecognizer


@pytest.fixture(scope="module")
def rules():
    from deid.vault import InMemoryTokenVault
    return Deidentifier(DeidConfig(engines=("rules",), threshold=0.3, mode="tokenize", secret="x" * 40,
                                   vault=InMemoryTokenVault()))


URLS = [
    ("See https://portal.example.org/patients/4482913 for results.", "https://portal.example.org/patients/4482913"),
    ("Portal: www.lakeviewclinic.com/login", "www.lakeviewclinic.com/login"),
    ("Visit lakeview-rheum.org today.", "lakeview-rheum.org"),
    ("Blog at maria-gonzalez.blogspot.com/2026/03", "maria-gonzalez.blogspot.com/2026/03"),
    ('Link "http://example.net/a?b=1&c=2" sent', "http://example.net/a?b=1&c=2"),
    ("Old site HTTP://EXAMPLE.ORG/X.", "HTTP://EXAMPLE.ORG/X"),
    ("Profile https://www.facebook.com/maria.gonzalez.4482", "https://www.facebook.com/maria.gonzalez.4482"),
    ("Clinic page clinic.example.co.uk/staff", "clinic.example.co.uk/staff"),
]


@pytest.mark.parametrize("text, url", URLS)
def test_sec10_the_url_recognizer_finds_web_addresses(text, url):
    found = [text[r.start:r.end] for r in SafeUrlRecognizer().analyze(text, ["URL"])]
    assert url in found, found


@pytest.mark.parametrize("text", ["maria.g@examplemail.com", "Take 2.5 mg q.d. x 3.5 days", "e.g. i.e. a.m. p.m.",
                                  "Ref range 3.5-5.0 mmol/L", "notes.txt and scan.pdf", "v1.2.3"])
def test_sec10_the_url_recognizer_leaves_emails_numbers_and_abbreviations(text):
    assert not SafeUrlRecognizer().analyze(text, ["URL"])


# pytest puts the parameter ID in PYTEST_CURRENT_TEST, limited to 32,767 characters on Windows.
@pytest.mark.parametrize("run", ["a." * 60000, "A-" * 60000, "x" * 120000, "a.b-" * 30000, "1." * 60000,
                                 "www." * 30000, "http://" + "a." * 60000],
                         ids=["dots", "hyphens", "letters", "mixed", "digits", "www", "scheme"])
def test_sec10_url_detection_takes_linear_time(run):
    t0 = time.perf_counter()
    SafeUrlRecognizer().analyze(run, ["URL"])
    assert time.perf_counter() - t0 < 1.5


def test_sec10_a_long_run_of_dots_is_checked_in_seconds(rules):
    t0 = time.perf_counter()
    rules.detect_with_review("a." * 40000)
    assert time.perf_counter() - t0 < 20


def test_sec10_presidio_s_quadratic_url_recognizer_is_not_used(rules):
    names = {r.__class__.__name__ for r in rules.analyzer.registry.recognizers}
    assert "UrlRecognizer" not in names and "SafeUrlRecognizer" in names


# -- logs ---------------------------------------------------------------------------------------------
def test_sec3_no_record_at_any_level_carries_document_text(rules):
    """Even with DEBUG turned on for every logger, no record of a check holds the seeded values."""
    seen = []

    class Keep(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    root = logging.getLogger()
    handler, level = Keep(level=logging.DEBUG), root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        rules.process("Patient: Maria Gonzalez  MRN: 4482913\nDOB: 03/14/1961\nDaughter Alicia called.", "g", "d")
        from PIL import Image
        import io
        picture = Image.new("RGB", (40, 20), "white")
        exif = Image.Exif()
        exif[0x013B] = "Maria Gonzalez"
        buffer = io.BytesIO()
        picture.save(buffer, "TIFF", exif=exif)
        Image.open(io.BytesIO(buffer.getvalue())).load()
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
    leaked = [m for m in seen if "Gonzalez" in m or "4482913" in m or "Alicia" in m]
    assert not leaked, leaked[:3]


@pytest.mark.parametrize("run", ["Mr. " + "Aa'-" * 15000, "a." * 30000, "QUJD" * 15000 + "==", "A-" * 30000,
                                 "data:image/png;base64," + "iVBORw0KGgo" * 6000],
                         ids=["name", "dots", "base64", "hyphens", "data-url"])
def test_sec10_the_clinic_patterns_take_linear_time(run):
    from deid.recognizers import ClinicalRegexRecognizer
    t0 = time.perf_counter()
    ClinicalRegexRecognizer().analyze(run, [])
    assert time.perf_counter() - t0 < 3


@pytest.mark.parametrize("text, value", [("Email maria.gonzalez@example.org today", "maria.gonzalez@example.org"),
                                          ("(m_g+rheum@clinic.example.com)", "m_g+rheum@clinic.example.com"),
                                          ("Signed: Grace Bell, MD", "Grace Bell"),
                                          ("Gallagher, Richard MD reviewed", "Gallagher, Richard"),
                                          ("Seen by O'Neil-Watkins, Dana RN", "O'Neil-Watkins, Dana")])
def test_sec10_anchored_patterns_still_find_addresses_and_signatures(rules, text, value):
    spans, _ = rules.detect_with_review(text)
    assert any(text[s.start:s.end] == value for s in spans), [text[s.start:s.end] for s in spans]


# -- memory on one long line (2026-12-10) ------------------------------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="getrusage does not exist on Windows; measured on Linux and macOS")
def test_sec10_one_long_line_is_read_by_spacy_in_pieces_with_bounded_memory():
    """spaCy keeps about 18 KB for each word of one pass: an 80 KB line of short pieces ("A-A-A-") took
    1.5 GB on Linux. Text longer than two pieces is read in pieces and joined into one document: about
    150 MB on Linux, 433 MB on the macOS build machine, which counts memory differently."""
    import subprocess
    script = ("import resource, sys; from deid.pipeline import DeidConfig, Deidentifier; from deid.vault import InMemoryTokenVault\n"
              "d = Deidentifier(DeidConfig(engines=('rules',), threshold=0.3, mode='tokenize', secret='x'*40, vault=InMemoryTokenVault()))\n"
              "d.detect_with_review('warm up')\n"
              "base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
              "d.detect_with_review('A-' * 40000)\n"
              "unit = 2 ** 20 if sys.platform == 'darwin' else 1024   # ru_maxrss: bytes on macOS, kilobytes on Linux\n"
              "print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - base) // unit)")
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stderr[-500:]
    assert int(out.stdout.strip().splitlines()[-1]) < 800


def test_sec10_detections_on_a_long_text_are_the_same_read_in_pieces(rules):
    from deid.pipeline import _nlp_artifacts, raw_results
    from deid.synth import SyntheticCorpus
    text = "\n\n".join(n.text for n in SyntheticCorpus(seed=7).generate(40))
    assert len(text) > 15000
    pieces = sorted((r.entity_type, r.start, r.end, round(r.score, 4)) for r in raw_results(rules.analyzer, text))
    whole = sorted((r.entity_type, r.start, r.end, round(r.score, 4))
                   for r in raw_results(rules.analyzer, text, piece=10 ** 9))
    assert pieces == whole
    assert _nlp_artifacts(rules.analyzer, text).tokens.text == text
