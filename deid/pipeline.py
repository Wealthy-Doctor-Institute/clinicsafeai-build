"""End-to-end de-identification pipeline (step 10 of the request flow).

Stages
  1 normalize   Unicode NFC; remove zero-width and soft-hyphen characters that can split a
                name so detectors miss it.
  2 detect      every selected engine scans the whole note independently; each finding keeps
                its engine, score and model id (provenance).
  3 filter      labels mapped to one taxonomy; durations, bare years, role words dropped.
  4 adjudicate  union of overlapping spans (recall-first); adjacent name parts joined;
                candidates scored between the review floor and the threshold that no accepted
                span covers become review items ("near misses").
  5 transform   vault tokens with Safe Harbor generalizations (product default), Safe Harbor
                tags, or type tags.
  6 verify      the OUTPUT is re-scanned by the deterministic rules and, optionally, by a
                verifier model from a different family than the primary detectors.
  7 gate        BLOCK on a detector error or unsupported content; PASS only when verification
                finds nothing and there are no near misses; otherwise REVIEW, with reason counts. Only PASS output should leave the clinic
                without a human review.
"""

from __future__ import annotations

import logging
import os
import re
import time
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache, partial
from itertools import accumulate

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry, RecognizerResult
from presidio_analyzer.context_aware_enhancers import LemmaContextAwareEnhancer
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import SpacyRecognizer
from spacy.lang.en.stop_words import STOP_WORDS

from .ages import OLD, over_89, read_age
from .misread import mended
from .models import spacy_model, verify_spacy, weights_from_file
from .chart_patterns import NAMED_DAYS, PARTS_OF_A_YEAR
from .deadline import check
from .names import COMMON_WORDS, NAME_TYPES, Named, NameIndex, known_as_person, name_key, promotable, relative_context
from .people import surname_left_out, mention_of, never_the_patient, number_beside, place_of, with_numbers
from .plain_text import Places, normalize_text
from .precision import (clinical_ranges, contextual_span, everyday_word, generic_words, identifying_details, inside,
                        second_look, table_label, titled, trim_name, used_as_word, weak_common_word)
from .recognizers import ENGINE_BUILDERS, ClinicalRegexRecognizer, SafeUrlRecognizer, chunk_text
from .refine import is_held, labelled_type, refine
from .release import release_gate
from .shared_calls import SharedCalls, SharingArgs
from .spans import Covered
from .taxonomy import (CLINICAL_TERMS, COUNTRIES, COUNTRY_CODES, SAFE_HARBOR_CATEGORY, TYPE_PRIORITY, US_STATES,
                       drug_like, to_canonical)
from .transform import Replacement, Transformer
from .vocabulary import NAMESAKES

log = logging.getLogger(__name__)

ENGINES = ("rules", "spacy", "gliner2", "nvidia", "openmed")      # local engines only (SEC-1)
DEFAULT_ENGINES = ("rules", "gliner2")

# How the short texts of a file share a call of each model: characters in a call, the lowest score
# that makes a text unsure, the score that needs no second look (deid/shared_calls.py, D-58). Larger
# calls save little more (300 characters: 0.46 of the calls, 450: 0.35) and read more words as names.
SHARING = {"gliner2": (300, 0.02, 0.5)}

# Presidio predefined recognizers that add noise without PHI value in clinical text.
_DROP_PREDEFINED = {"CryptoRecognizer", "NhsRecognizer", "AuTfnRecognizer", "AuAbnRecognizer",
                    "AuAcnRecognizer", "AuMedicareRecognizer", "SgFinRecognizer",
                    "InPanRecognizer", "InAadhaarRecognizer", "InVehicleRegistrationRecognizer",
                    "InVoterRecognizer", "InPassportRecognizer", "EsNifRecognizer",
                    "EsNieRecognizer", "ItFiscalCodeRecognizer", "ItDriverLicenseRecognizer",
                    "ItVatCodeRecognizer", "ItPassportRecognizer", "ItIdentityCardRecognizer",
                    "PlPeselRecognizer", "FiPersonalIdentityCodeRecognizer", "UkNinoRecognizer",
                    "UrlRecognizer"}      # quadratic on long runs: replaced by SafeUrlRecognizer (SEC-10)

# Tokens that NER models sometimes label as names but are not identifiers.
_NAME_STOPWORDS = {
    "patient", "pt", "doctor", "dr", "physician", "provider", "nurse", "mother", "father",
    "sister", "brother", "wife", "husband", "son", "daughter", "family", "attending", "md",
    "rheumatology", "clinic", "hospital", "plan", "assessment", "history", "hpi", "ros",
    "exam", "labs", "impression", "subjective", "objective", "medications", "allergies",
    # people in general and pronouns: never a name (QA-017)
    "woman", "man", "male", "female", "lady", "gentleman", "boy", "girl", "child", "adult", "person", "people",
    "neighbor", "neighbour", "friend", "caregiver", "carer", "partner", "spouse", "he", "she", "they", "him",
    "her", "his", "them", "who", "we", "i", "you", "it", "staff", "team", "interpreter", "caller", "driver",
}
_MONTH_WORD = re.compile(r"(?i)(?<![^\W\d_])(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|janvier|f[ée]vrier|avril|"
                         r"mai|juin|juillet|ao[uû]t|d[ée]cembre|enero|abril|mayo|agosto|diciembre|j[äa]nner|m[äa]rz|"
                         r"oktober|dezember|gennaio|maggio|giugno|luglio|settembre|ottobre|dicembre|fevereiro|"
                         r"mar[çc]o|setembro|outubro|dezembro)(?![^\W\d_])")      # "28Oct2026" holds a month too
_DURATION = re.compile(r"(?i)^\s*(\d+|a|one|two|three|four|five|six|several|few)\s*"
                       r"(-|\s)?(day|week|month|year|hour|minute|wk|mo|yr)s?\b")
# The time of day a model takes along with a date ("13-Feb-2024 06:26"): not an identifier, and left as
# written when the model reads the line alone, so also when it reads it among others (D-58).
_CLOCK_AFTER = re.compile(r"(?i)(?<=\d)[ \t,]+(?:at[ \t]+)?\d{1,2}:\d{2}(?::\d{2})?(?:[ \t]?[ap]\.?m\.?)?$")
_POSSESSIVE = re.compile(r"['’]s")
_PURE_YEAR = re.compile(r"^\s*(?:18|19|20)\d{2}\s*$")
# Identifier types that are numbers or codes: a hit with no digit in it is a label or a device word
# ("MRN#", "Pacemaker", "Account number"), unless it is a number read out in words.
_NEEDS_DIGIT = {"SSN", "MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID", "PHONE", "FAX",
                "ZIP", "IP", "BIOMETRIC"}
_DIGIT_WORDS = re.compile(r"(?i)\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b")
# Text made only of field-label words ("mrn,dob", "Account number", "MRN#"): never an identifier.
_LABEL_ONLY = re.compile(
    r"(?i)^(?:(?:patient|pt|mrn|mr|medical|record|chart|dob|date|of|birth|member|subscriber|policy|group|account|"
    r"acct|ssn|social|security|phone|tel|cell|mobile|fax|e-?mail|npi|dea|license|licence|lic|plan|claim|encounter|"
    r"visit|accession|specimen|serial|device|vin|plate|ip|id|number|no|num|name|address|zip|code|sex|age)"
    r"(?![a-z0-9])[\s_\-/#.:(),]*)+$")
_US_ZIP = re.compile(r"\d{5}(?:-\d{4})?")
_NAMED_TIME = re.compile(rf"\b(?:{NAMED_DAYS}|{PARTS_OF_A_YEAR})")
_NUMERIC_DATE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](?:18|19|20)\d{2}")
_TAG = re.compile(r"\[[A-Z_]+\]")
_STRUCTURED = {"SSN", "MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID",
               "EMAIL", "URL", "IP", "PHONE", "FAX", "ZIP", "DATE", "AGE", "BIOMETRIC"}
# Types whose miss is a direct identifier leak: near misses of these go to review.
HIGH_RISK = {"PATIENT", "DOCTOR", "PERSON", "SSN", "MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE",
             "DEVICE", "VEHICLE", "ID", "EMAIL", "URL", "IP", "PHONE", "FAX", "DATE", "STREET",
             "CITY", "ZIP", "LOCATION", "HOSPITAL", "USERNAME", "BIOMETRIC"}
_KEEP_TYPES = {"STATE", "COUNTRY", "PROFESSION"}
# A field label in front of a value ("MRN: ", "Member ID: "). Never a URL scheme ("https:").
_FIELD_LABEL = re.compile(
    r"(?i:(?:patient |pt )?(?:mrn|mr#|medical record(?: number| no\.?)?|chart(?: number| no\.?)?|dob|"
    r"date of birth|member(?: id)?|subscriber(?: id)?|policy(?: number| no\.?)?|group(?: number| no\.?)?|"
    r"account(?: number| no\.?)?|acct|ssn|social security(?: number| no\.?)?|phone|tel|cell|fax|e-?mail|"
    r"npi|dea|license|lic\.?|plan|claim|encounter|visit|accession|specimen|serial(?: no\.?)?|device|"
    r"vin|plate|ip|id))\s*(?:#|no\.?|number)?\s*[:#]\s*")
_NO_LABEL_TRIM = {"URL", "EMAIL", "IP"}


@dataclass
class Span:
    start: int
    end: int
    entity: str
    score: float
    sources: set[str] = field(default_factory=set)
    evidence: dict[str, float] = field(default_factory=dict)   # engine -> best score
    canonical: str | None = None     # full name to look up in the vault for a linked name variant
    held: bool = False               # asked about, whatever its score (deid/proof.py)

    def length(self) -> int:
        return self.end - self.start


@dataclass
class DeidConfig:
    engines: tuple[str, ...] = DEFAULT_ENGINES
    mode: str = "safe_harbor"
    threshold: float = 0.30          # recall-first default
    secret: str = field(default_factory=lambda: os.getenv("DEID_SECRET", "change-me-local-dev-only"))
    allow_list: tuple[str, ...] = ()
    residual_scan: bool = True
    review_floor: float = 0.15       # model candidates in [review_floor, threshold) become review items
    verify_engines: tuple[str, ...] = ()   # model rescan of the output, e.g. ("openmed",)
    normalize: bool = True
    vault: object | None = None      # contracts.TokenVault, required by mode="tokenize"


@dataclass
class DeidResult:
    text: str                        # what may be shared: everything that was not replaced as the caller wrote it
    spans: list[Span]
    replacements: list[Replacement]
    residual: list[dict]
    audit: dict
    source: str = ""                 # the normalized input that offsets refer to
    review: list[dict] = field(default_factory=list)
    # Fail closed: a result is never "ready" unless release_gate() says so (invariant 7).
    gate: dict = field(default_factory=lambda: {"status": "BLOCK", "reasons": {"not_evaluated": 1}})
    index_map: Places | None = None      # normalized offsets -> the caller's text
    plain: str = ""                      # `text` in the form the second check read; offsets in `residual` refer to it

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a span in `source` back to the caller's original text."""
        if self.index_map is None:
            return start, end
        return self.index_map.original(start, end)

    def findings_table(self, source_text: str | None = None) -> list[dict]:
        rows = []
        for r in self.replacements:
            row = {"entity": r.entity, "safe_harbor": SAFE_HARBOR_CATEGORY.get(r.entity),
                   "start": r.start, "end": r.end, "action": r.action, "replacement": r.new_text}
            if source_text is not None:
                row["original"] = source_text[r.start:r.end]
            rows.append(row)
        return rows


_SPACY_NAMES_ONLY = ("parser", "ner")       # steps of the spaCy model that only its own names need


@lru_cache(maxsize=2)
def _nlp_engine(names: bool = False):
    """The spaCy model. The rules use its words and word forms only; with `names` it also runs the
    steps that find names, for the "spacy" engine (word forms are the same with and without, D-58)."""
    model_name = spacy_model()
    verify_spacy(model_name)                 # SHA-256 manifest check before load (SEC-2)
    provider = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": model_name}],
    })
    engine = provider.create_engine()
    if not names:
        nlp = engine.nlp["en"]
        for step in _SPACY_NAMES_ONLY:
            if step in nlp.pipe_names:
                nlp.remove_pipe(step)
    return engine


class _ContextWords(LemmaContextAwareEnhancer):
    """Presidio's context words, without reading every token and key word of the text for each finding (F-37)."""

    def enhance_using_context(self, text, raw_results, nlp_artifacts, recognizers, context=None):
        if nlp_artifacts is not None:
            nlp_artifacts.keywords = frozenset(nlp_artifacts.keywords)      # asked for every token near a finding
        return super().enhance_using_context(text, raw_results, nlp_artifacts, recognizers, context)

    @staticmethod
    def _find_index_of_match_token(word, start, tokens, tokens_indices):
        # the first token that ends behind the start; Presidio's own search reads every token before it
        at = bisect_right(range(len(tokens)), start, key=lambda i: tokens_indices[i] + len(tokens[i]))
        if at == len(tokens):
            raise ValueError("no token at the place of a finding")
        return at


@lru_cache(maxsize=16)
def _analyzer(engines: tuple[str, ...], threshold: float) -> AnalyzerEngine:
    unknown = set(engines) - set(ENGINES)
    if unknown:
        raise ValueError(f"Unknown engines: {sorted(unknown)}. Valid: {ENGINES}")
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.load_predefined_recognizers(languages=["en"])
    for rec in list(registry.recognizers):
        name = rec.__class__.__name__
        if name in _DROP_PREDEFINED:
            registry.remove_recognizer(rec.name)
        elif name == "SpacyRecognizer" and "spacy" not in engines:
            registry.remove_recognizer(rec.name)
        elif name not in {"SpacyRecognizer"} and "rules" not in engines:
            registry.remove_recognizer(rec.name)
    if "rules" in engines:
        registry.add_recognizer(ClinicalRegexRecognizer())
        registry.add_recognizer(SafeUrlRecognizer())
    if set(engines) & set(ENGINE_BUILDERS):
        from .attention import keep_positions        # loads the model libraries: only where a model runs
        keep_positions()
    for eng in engines:
        if eng in ENGINE_BUILDERS:
            with weights_from_file() if eng == "gliner2" else nullcontext():
                rec = ENGINE_BUILDERS[eng](threshold)
                rec.load()
            share_calls(rec)
            registry.add_recognizer(rec)
    return AnalyzerEngine(registry=registry, nlp_engine=_nlp_engine("spacy" in engines), supported_languages=["en"],
                          context_aware_enhancer=_ContextWords())


def share_calls(rec) -> None:
    """Let the short texts of a file share calls of this model (deid/shared_calls.py)."""
    floor = rec.threshold
    size, watch, sure = SHARING.get(rec.engine, (0, floor, floor))
    args = SharingArgs(size=size, floor=floor, watch=min(watch, floor), sure=max(sure, floor))
    rec.threshold = args.watch
    rec.calls = SharedCalls(rec._predict, args)
    rec._predict = rec.calls.predict


# spaCy keeps about 18 KB for each word of one pass (its first layer's output for the whole text): one
# 80 KB line of short pieces ("A-A-A-") took 1.5 GB. Longer text is read in pieces and joined (SEC-10).
NLP_PIECE = 5000
_PIECE_CUTS = (re.compile(r"\n"), re.compile(r"[.!?;][ \t]"), re.compile(r"[ \t]"))


def _pieces(text: str, size: int) -> list[str]:
    """Pieces of at most about `size` characters that join back to `text`: cut after a line break, else
    after a sentence end, else after a space, else anywhere."""
    out, start = [], 0
    while len(text) - start > size:
        window = text[start:start + size]
        cut = None
        for pattern in _PIECE_CUTS:
            ends = [m.end() for m in pattern.finditer(window)]
            ends = [e for e in ends if e >= size // 2]
            if ends:
                cut = ends[-1]
                break
        cut = cut or size
        out.append(text[start:start + cut])
        start += cut
    out.append(text[start:])
    return out


def _nlp_artifacts(analyzer: AnalyzerEngine, text: str, piece: int = NLP_PIECE):
    """Presidio's NLP step (word forms for the context step; spaCy's names when that engine is used) on
    the whole text, run on pieces of it when it is long and joined into one document."""
    engine = analyzer.nlp_engine
    nlp = getattr(engine, "nlp", None)
    if len(text) <= 2 * piece or not isinstance(nlp, dict) or "en" not in nlp \
            or not hasattr(engine, "_doc_to_nlp_artifact"):
        return engine.process_text(text, "en")
    from spacy.tokens import Doc

    docs = []
    for part in _pieces(text, piece):
        check()
        docs.append(nlp["en"](part))
    doc = Doc.from_docs(docs, ensure_whitespace=False, exclude=["tensor", "user_data"])
    if doc.text != text:                         # never: the pieces join back exactly; read whole if not
        return engine.process_text(text, "en")
    return engine._doc_to_nlp_artifact(doc, "en")


def raw_results(analyzer: AnalyzerEngine, text: str, piece: int = NLP_PIECE):
    """Run every recognizer and keep all results.

    AnalyzerEngine.analyze() de-duplicates overlapping results, which discards the
    labelled-rule evidence (e.g., FAX vs PHONE, HEALTH_PLAN vs MRN) that span merging
    relies on, so recognizers are invoked directly. Context enhancement is still applied.

    spaCy reads the text only when something needs its words: its own recognizer, or a result whose
    score the words around it can raise. Most lines have neither (D-58).
    """
    recognizers = analyzer.registry.get_recognizers(language="en", all_fields=True)
    reads_spacy = any(isinstance(rec, SpacyRecognizer) for rec in recognizers)
    nlp_artifacts = _nlp_artifacts(analyzer, text, piece) if reads_spacy else None
    results = []
    for rec in recognizers:
        check()
        try:
            found = rec.analyze(text=text, entities=rec.supported_entities, nlp_artifacts=nlp_artifacts) or []
        except Exception as exc:  # one failing engine must not silently drop the others
            raise RuntimeError(f"Recognizer {rec.name} failed: {exc}") from exc
        for r in found:
            meta = dict(r.recognition_metadata or {})
            meta.setdefault("recognizer_name", rec.name)
            r.recognition_metadata = meta
        results.extend(found)
    with_context = {rec.id for rec in recognizers if rec.context}
    if not any(r.recognition_metadata.get(RecognizerResult.RECOGNIZER_IDENTIFIER_KEY) in with_context for r in results):
        return results
    if nlp_artifacts is None:
        nlp_artifacts = _nlp_artifacts(analyzer, text, piece)
    return analyzer.context_aware_enhancer.enhance_using_context(
        text=text, raw_results=results, nlp_artifacts=nlp_artifacts, recognizers=recognizers)


def _engine_of(result) -> str:
    meta = result.recognition_metadata or {}
    if "engine" in meta:
        return meta["engine"]
    name = meta.get("recognizer_name", "")
    return "spacy" if "Spacy" in name else "rules"


def _trim(text: str, s: int, e: int) -> tuple[int, int]:
    """Strip whitespace, punctuation and unbalanced brackets from span edges."""
    s, e = max(0, s), min(len(text), e)
    while True:
        s0, e0 = s, e
        while s < e and (text[s].isspace() or text[s] in ",;:.[]\"'"):
            s += 1
        while e > s and (text[e - 1].isspace() or text[e - 1] in ",;:[]\"'"):
            e -= 1
        frag = text[s:e]
        if frag.startswith("(") and ")" not in frag:
            s += 1
        if frag.endswith(")") and "(" not in frag:
            e -= 1
        if (s, e) == (s0, e0):
            return s, e


def _snap_to_words(text: str, s: int, e: int) -> tuple[int, int]:
    """Widen a span that starts or stops inside a word to the whole word. A model span such as
    "63387 Simon Burg" in "63387 Simon Burgs" would otherwise leave part of the identifier."""
    while s > 0 and text[s - 1].isalnum() and text[s].isalnum():
        s -= 1
    while e < len(text) and text[e].isalnum() and text[e - 1].isalnum():
        e += 1
    return s, e


def _relative_first_name(text: str, start: int, end: int, entity: str) -> bool:
    """D-23: a model reported a lower-case name right after a family word ("her daughter alicia",
    "her son, jamal"). One or two lower-case words, neither a common English word nor a clinical
    term, are replaced without asking. A lower-case name anywhere else stays a review item."""
    if entity not in NAME_TYPES:
        return False
    words = text[start:end].split()
    if not 1 <= len(words) <= 2 or not all(w.isalpha() and w.islower() and len(w) > 1 for w in words):
        return False
    if any(w in COMMON_WORDS or w in _STOP_WORDS or w in _CLINICAL_LOWER for w in words):
        return False
    return relative_context(text, start)


def _caseless(value: str) -> bool:
    """Written in a script without capital letters (Chinese, Arabic, Korean, Hindi...)."""
    letters = [c for c in value if c.isalpha()]
    return bool(letters) and not any(c.isupper() or c.islower() for c in letters)


def retype(entity: str, value: str) -> str:
    """Correct a type the value itself contradicts (QA-003, QA-004, QA-016): a "ZIP code" that is not
    five digits is another number, a "state" that is not a US state is a smaller place, a "phone
    number" written as a date is a date, and "US" is a country."""
    v = value.strip()
    # A facility prediction alone does not imply medical care. Keep the whole school name hidden.
    if entity in ("HOSPITAL", "LOCATION", "CITY") and re.search(r"(?i)\s(?:elementary|school)\.?$", v):
        return "ORGANIZATION"
    if entity == "ZIP" and not _US_ZIP.fullmatch(v):
        return "LOCATION" if any(c.isalpha() for c in v) else "ID"
    if entity == "STATE" and v.casefold().strip(". ") not in US_STATES:
        if v.casefold().strip(". ") in COUNTRY_CODES or " ".join(v.casefold().strip(". ").split()) in COUNTRIES:
            return "COUNTRY"
        # A country ("France") is larger than a state and kept, as a state is. A town that shares a
        # country's name is not affected: only what a detector called a state is looked up here.
        # A written-out place ("Lucas County") is smaller than a state. Two or three capitals that are
        # not a state stay as they are: a credential ("NP") or a province code, never a small place.
        return "LOCATION" if sum(c.isalpha() for c in v) >= 4 and not v.isupper() else entity
    if entity in ("ORGANIZATION", "LOCATION", "CITY") and v.casefold().strip(". ") in COUNTRY_CODES:
        return "COUNTRY"
    if entity in ("PHONE", "FAX") and (m := _NUMERIC_DATE.fullmatch(v)):
        a, b = int(m.group(1)), int(m.group(2))
        if 1 <= a <= 31 and 1 <= b <= 31 and (a <= 12 or b <= 12):
            return "DATE"
    return entity


def _labelled_field(result) -> bool:
    """The rules found the value under a label that names a person ("NOK: hope turner",
    "patient/firstName: will"): its casing says nothing (recognizers.field_hits)."""
    explanation = getattr(result, "analysis_explanation", None)
    return getattr(explanation, "pattern", None) == "labelled field"


def _plausible(entity: str, value: str, allow_lower: bool = False) -> bool:
    v = mended(value.strip())                  # "0l/l2/l958" and "0kafor" are a date and a name (deid/misread.py)
    if not v or not any(c.isalnum() for c in v):
        return False
    if _LABEL_ONLY.match(v):
        return False                           # "MRN#", "Account number", "mrn,dob": labels, not values
    if entity == "DATE":
        if _DURATION.match(v):
            return False                       # durations are not PHI
        if _PURE_YEAR.match(v):
            return int(v) < date.today().year - 89     # a bare year is PHI only when it shows an age over 89
        return bool(_MONTH_WORD.search(v) or _NAMED_TIME.search(v) or re.search(r"\d{1,4}[/.-]\d{1,2}|\d[ ]?[/.-][ ]?\d{1,2}[ ]?[/.-][ ]?\d{4}|\d\.[IVX]+\.\d{4}", v)
                    or re.fullmatch(r"\d{6}(?:\d{2})?|\d{12}(?:\d{2})?|(?:the )?\d{1,2}(?:st|nd|rd|th)", v))
    if entity == "AGE":
        return bool(re.search(r"\d", v)) or read_age(v) is not None and over_89(v)
    if entity in _NEEDS_DIGIT and not re.search(r"\d", v):
        return len(_DIGIT_WORDS.findall(v)) >= 7
    if entity in ("PHONE", "FAX") and len(re.sub(r"\D", "", v)) < 7:
        return False                           # "at 0800": a time; a phone number has seven digits or more
    if entity in {"PATIENT", "DOCTOR", "PERSON", "USERNAME", "ORGANIZATION", "LOCATION", "CITY"} \
            and " " not in v and drug_like(v):
        return False                           # "palovarotene", "adalimumab": a medicine
    if entity in {"PATIENT", "DOCTOR", "PERSON"}:
        words = [w.strip(".,").lower() for w in v.split()]
        if all(w in _NAME_STOPWORDS for w in words):
            return False
        # Lower-case names are accepted only as review candidates (never auto-transformed). Scripts
        # without capital letters cannot carry that signal: such a name is judged by its score.
        return allow_lower or any(c.isupper() for c in v) or _caseless(v)
    return True


_AGE_AFTER_NAME = re.compile(rf"[ ]\((?P<age>{OLD})\)")
_TWO_NAMES = re.compile(r"[^\W\d_]{2}.*[ ][^\W\d_]{2}")


def _ages_after_names(text: str, spans: list[Span]) -> list[Span]:
    """"Oona Sorrel (91)": a number over 89 in brackets right after a whole name is an age; after a surname alone it
    may be the number of a reference."""
    return [Span(m.start("age"), m.end("age"), "AGE", sp.score, {"rules"}, {"rules": sp.score}) for sp in spans
            if sp.entity in ("PATIENT", "PERSON") and _TWO_NAMES.search(text[sp.start:sp.end]) and (m := _AGE_AFTER_NAME.match(text, sp.end))]


def merge_spans(spans: list[Span]) -> list[Span]:
    """Union overlapping spans (recall-first). The merged span covers every member. Its type
    comes from the members at least 80% as long as the longest member: a labelled rule
    match for a structured identifier wins first, then the higher-priority type (e.g.,
    PATIENT over PERSON), then the higher score."""
    if not spans:
        return []
    spans = sorted(spans, key=lambda s: (s.start, -s.end))
    groups: list[list[Span]] = [[spans[0]]]
    g_end = spans[0].end
    for s in spans[1:]:
        if s.start < g_end:
            groups[-1].append(s)
            g_end = max(g_end, s.end)
        else:
            groups.append([s])
            g_end = s.end
    merged = []
    for g in groups:
        start, end = min(s.start for s in g), max(s.end for s in g)
        longest = max(s.length() for s in g)
        dominant = [s for s in g if s.length() >= 0.8 * longest
                    or ("rules" in s.sources and s.entity in _STRUCTURED and s.length() >= 0.5 * longest)]
        # A labelled rule match ("Member ID: ...") is the most reliable type signal for
        # structured identifiers, so it outranks model labels for the same span.
        def rank(s: Span):
            ruled = "rules" in s.sources and s.entity in _STRUCTURED
            # A labelled pattern (0.9 and more) outranks one that matches a shape: "PM749078" can be a driver's
            # licence, "Pacemaker serial no. PM749078" is a device.
            sure = (s.score >= 0.9) + (s.score >= 0.8) if ruled else 0
            return (s.entity not in _KEEP_TYPES, ruled, sure, s.length() if ruled else 0,
                    TYPE_PRIORITY.get(s.entity, 0), s.score)
        # A kept type (state, country, profession) never absorbs an identifier: if any member
        # is an identifier type, the merged span is typed as one.
        non_keep = [s for s in g if s.entity not in _KEEP_TYPES]
        pool = [s for s in dominant if s.entity not in _KEEP_TYPES] or (non_keep if non_keep else dominant)
        best = max(pool, key=rank)
        evidence: dict[str, float] = {}
        for s in g:
            for eng, sc in (s.evidence or {e: s.score for e in s.sources}).items():
                evidence[eng] = max(evidence.get(eng, 0.0), sc)
        merged.append(Span(start, end, best.entity, max(s.score for s in g),
                           set().union(*(s.sources for s in g)), evidence))
    return merged


# After the given name, another comma and a capitalised word that is not a credential: a list.
_LIST_GOES_ON = re.compile(r",\s*(?!(?:MD|M\.D\.|DO|NP|PA|PA-C|RN|PhD|DDS|DMD|DVM|APRN|FNP)\b)[A-Z]")


def _surname_first(text: str, prev: Span, s: Span, gap: str) -> bool:
    """ "NGUYEN, CHRISTOPHER" or "Nguyen, Christopher": one surname, a comma, the given name (D-40).
    Not a list of surnames ("Drs. Lee, Park, Shah"): the surname is not itself after a comma, and
    no further comma-separated name follows."""
    return (gap == ", " and " " not in text[prev.start:prev.end]
            and not text[:prev.start].rstrip().endswith(",")
            and _LIST_GOES_ON.match(text, s.end) is None)


def join_name_parts(spans: list[Span], text: str) -> list[Span]:
    """Join adjacent name spans separated only by spaces or a middle initial, so detectors
    that label first and last names separately (OpenMed) yield one name, and surrogates stay
    consistent ("Maria L. Gonzalez" -> one replacement). A name written surname first
    ("NGUYEN, CHRISTOPHER") is one name, and a town found in two pieces separated by one space
    ("North" and "Kara") is one town (D-40). Other identifiers side by side stay apart: two dates
    are two dates, each reduced to its own year."""
    out: list[Span] = []
    for s in spans:
        if out and out[-1].entity == s.entity == "CITY" and text[out[-1].end:s.start] == " ":
            prev = out[-1]
            ev = dict(prev.evidence)
            for k, v in s.evidence.items():
                ev[k] = max(ev.get(k, 0.0), v)
            out[-1] = Span(prev.start, s.end, "CITY", max(prev.score, s.score), prev.sources | s.sources, ev)
            continue
        if out and out[-1].entity in NAME_TYPES and s.entity in NAME_TYPES:
            gap = text[out[-1].end:s.start]
            if (re.fullmatch(r" {1,2}|\s?[A-Z]\.\s?| [A-Z]\. ", gap) is not None
                    or _surname_first(text, out[-1], s, gap)):
                prev = out[-1]
                ent = max((prev.entity, s.entity), key=lambda e: TYPE_PRIORITY.get(e, 0))
                ev = dict(prev.evidence)
                for k, v in s.evidence.items():
                    ev[k] = max(ev.get(k, 0.0), v)
                out[-1] = Span(prev.start, s.end, ent, max(prev.score, s.score), prev.sources | s.sources, ev)
                continue
        out.append(s)
    return out


_REPEATED = re.compile(r"(?s)(\S.{1,38}?\S)(?:[ \t\n,;]+\1){2,}")


def _split_repeats(text: str, span: Span) -> list[Span]:
    """One model span over the same name written many times in a row ("Grace Liu Grace Liu ...") is
    that name each time, not one long name."""
    if span.entity not in NAME_TYPES or not (m := _REPEATED.fullmatch(text, span.start, span.end)):
        return [span]
    unit = m.group(1)
    return [Span(i.start() + span.start, i.end() + span.start, span.entity, span.score, set(span.sources), dict(span.evidence))
            for i in re.finditer(re.escape(unit), text[span.start:span.end])]


_CLINICAL_LOWER = frozenset(t.lower() for t in CLINICAL_TERMS)
_STOP_WORDS = frozenset(STOP_WORDS)

# Decision D-23. A generational suffix is part of the name it follows ("Robert Hale Jr.",
# "John Smith III") and is replaced with it. Titles ("Mrs.", "Dr.") and credentials ("MD", "DVM") stay
# readable: they are not identifiers, and "Dear Dr. [DOCTOR-...]" keeps the letter readable.
_SUFFIX_AFTER = re.compile(r",?[ \t]+(?:Jr\.?|Sr\.?|II|III|IV)(?![\w-])")


def extend_name_affixes(spans: list[Span], text: str) -> list[Span]:
    """Extend each name span over generational suffixes right after it, and drop any other span
    inside the extension."""
    out = list(spans)
    for i, sp in enumerate(out):
        if sp.entity not in NAME_TYPES:
            continue
        end = sp.end
        while m := _SUFFIX_AFTER.match(text, end):
            end = m.end()
        if end != sp.end:
            out[i] = Span(sp.start, end, sp.entity, sp.score, sp.sources, sp.evidence)
    names = [x for x in out if x.entity in NAME_TYPES]
    names.sort(key=lambda n: n.start)
    starts, reach = [n.start for n in names], list(accumulate((n.end for n in names), max))
    return [x for x in out if x.entity in NAME_TYPES
            or not (at := bisect_right(starts, x.start)) or reach[at - 1] < x.end]      # no name holds it


class Deidentifier:
    def __init__(self, config: DeidConfig | None = None):
        self.config = config or DeidConfig()
        c = self.config
        floor = min(c.review_floor, c.threshold)
        # Models run at the review floor so that below-threshold candidates can be reviewed.
        self.analyzer = _analyzer(tuple(sorted(c.engines)), floor)
        self.transformer = Transformer(c.mode, c.secret, vault=c.vault)
        self._allow = frozenset(a.strip().lower() for a in c.allow_list)
        self._residual_analyzer = _analyzer(("rules",), 0.5) if c.residual_scan else None
        unknown = set(c.verify_engines) - set(ENGINES)
        if unknown:
            raise ValueError(f"Unknown verify engines: {sorted(unknown)}")
        checkers = tuple(sorted(set(c.verify_engines) - {"rules"}))    # `residual` always runs the rules itself
        self._verifier = _analyzer(checkers, c.threshold) if checkers else None

    @contextmanager
    def sharing(self, texts: Iterable[str], check: bool = False) -> Iterator[None]:
        """
        While this lasts, short texts that stand next to each other share calls of the models
        (deid/shared_calls.py).

        Args:
            texts (Iterable[str]): The texts of a file about to be read, in its order.
            check (bool): They go to the second check (`residual`), not to detection.
        """
        analyzer = self._verifier if check else self.analyzer
        recognizers = [] if analyzer is None else [r for r in analyzer.registry.recognizers if hasattr(r, "calls")]
        texts = list(texts)
        ruled: dict[str, bytearray] = {}
        with ExitStack() as calls:
            for rec in recognizers:
                pieces = [piece for text in texts for _, piece in chunk_text(text, rec.max_chars) if piece.strip()]
                settled = None if check else partial(self._settled, ruled, rec.labels)
                calls.enter_context(rec.calls.over(pieces, settled))
            yield

    def _settled(self, ruled: dict[str, bytearray], labels: dict[str, str], text: str, start: int, end: int,
                 label: str) -> bool:
        """Whether a model's candidate needs no second look: detection would drop it at any score or leave
        it as written, or the rules have found all of it. `ruled` keeps what the rules cover in each text."""
        found = self._shaped(text, clinical_ranges(text), start, end, labels.get(label) or label, "model")
        if found is None or found[2] in _KEEP_TYPES or self._as_written(text, *found, False) is None:
            return True
        if text not in ruled:
            ruled[text] = bytearray(len(text))
            for span in self._candidates(_analyzer(("rules",), 0.5), text, self.config.threshold)[0]:
                ruled[text][span.start:span.end] = b"\x01" * (span.end - span.start)
        return all(ruled[text][i] or not text[i].isalnum() for i in range(found[0], found[1]))

    def _allowed(self, value: str) -> bool:
        """On the allow list in any casing, but "Ana", "Tia" and "Allegra" are names where the list has ANA, TIA and
        a medicine (D-59)."""
        value = value.strip()
        return value.lower() in self._allow and not (value.istitle() and value.lower() in NAMESAKES)

    # -- detection and adjudication ---------------------------------------------
    def _candidates(self, analyzer, text: str, floor: float) -> tuple[list[Span], list[Span], list[dict]]:
        """Returns (candidates, lowercase_names, detector_errors). Lower-case name spans are kept
        apart: they are never auto-transformed, but always reviewed, whatever their score."""
        out, lower, errors = [], [], []
        clinical = clinical_ranges(text)          # "Murphy's sign", "INR 2.3", "5/5 strength" (D-43)
        for r in refine(text, raw_results(analyzer, text), clinical):
            eng = _engine_of(r)
            if r.entity_type == "DETECTOR_ERROR":
                errors.append({"kind": "detector_error", "entity": "UNKNOWN", "start": r.start,
                               "end": r.end, "score": 1.0, "sources": [eng]})
                continue
            found = None if r.score < floor else self._shaped(text, clinical, r.start, r.end, r.entity_type, eng)
            if found is None:
                continue
            s, e, ent = found
            span = Span(s, e, ent, float(r.score), {eng}, {eng: float(r.score)})
            if is_held(r):                    # reads like clinical text without proof of it (D-59)
                span.held = True
                lower.append(span)
            elif (lower_only := self._as_written(text, s, e, ent, _labelled_field(r))) is not None:
                (lower if lower_only else out).append(span)
        return out, lower, errors

    def _shaped(self, text: str, clinical: list, start: int, end: int, entity: str,
                engine: str) -> tuple[int, int, str] | None:
        """
        A detector's answer with its edges and type put right, whatever its score.

        Args:
            text (str): The text it is in.
            clinical (list): `clinical_ranges(text)`.
            start (int): Its first character.
            end (int): The character after it.
            entity (str): The type the detector gave it.
            engine (str): The detector.

        Returns:
            tuple | None: Its start, end and type; None when the text around it shows it is no identifier.
        """
        if self._allowed(text[start:end]):
            return None
        ent = to_canonical(entity)
        if ent is None:
            return None
        s, e = _trim(text, start, end)
        if ent not in _STRUCTURED and e > s:
            s, e = _snap_to_words(text, s, e)
        if (ent in _STRUCTURED and ent not in _NO_LABEL_TRIM
                and (m := _FIELD_LABEL.match(text, s, e)) and m.end() < e):
            s = m.end()               # keep a known field label ("MRN:") readable; transform the value
        if ent in NAME_TYPES:
            s, e = trim_name(text, s, e)      # "Iris coloboma" -> "Iris"
        if ent == "DATE" and (m := _CLOCK_AFTER.search(text[s:e])) and _plausible(ent, text[s:s + m.start()]):
            e = s + m.start()
        if e <= s or inside(clinical, s, e, text) and not (ent == "MRN" and labelled_type(text, s) == ent):      # "MRN: B12"
            return None
        if engine != "rules" and table_label(text, s, e, ent):
            return None                   # "Dose", "Temp", a logo monogram (D-45)
        context = contextual_span(text, s, e, retype(ent, text[s:e]))
        return None if context is None else (context[0], e, context[1])

    @staticmethod
    def _as_written(text: str, s: int, e: int, ent: str, labelled: bool) -> bool | None:
        """Whether a value has the form of its type: False when it has, True for a name in lower case, which is
        only asked about, None when it has not. Under a person's label (`labelled`) any casing will do
        (contract 0.10.0)."""
        value = text[s:e]
        if _plausible(ent, value) or _relative_first_name(text, s, e, ent) or (
                labelled and _plausible(ent, value, allow_lower=True)):
            return False
        named = _plausible(ent, value, allow_lower=True) or titled(text, s) and value.isalpha()      # "mr good"
        return True if ent in NAME_TYPES and named else None

    def detect_with_review(self, text: str) -> tuple[list[Span], list[dict]]:
        c = self.config
        cands, lower, errors = self._candidates(self.analyzer, text, min(c.review_floor, c.threshold))
        strong = [x for x in cands if x.score >= c.threshold]
        # "Okafor, Daniel C.": a surname a model was unsure of, right before a comma and a given name
        # it was sure of, is the same person's surname (QA-018).
        for x in cands:
            if x.score < c.threshold and x.entity in NAME_TYPES and " " not in text[x.start:x.end] \
                    and text[x.start:x.start + 1].isupper():
                after = next((y for y in strong if y.entity in NAME_TYPES and text[x.end:y.start] == ", "), None)
                if after is not None and _surname_first(text, x, after, ", "):
                    strong.append(Span(x.start, x.end, after.entity, after.score, set(x.sources), dict(x.evidence)))
        spans = extend_name_affixes(join_name_parts(merge_spans(strong), text), text)
        spans = [part for sp in spans for part in _split_repeats(text, sp)]
        spans = merge_spans(spans + _ages_after_names(text, spans))
        covered = bytearray(len(text) + 1)
        for sp in spans:
            covered[sp.start:sp.end] = b"\x01" * (sp.end - sp.start)

        def uncovered(x: Span) -> bool:
            return any(not covered[i] and text[i].isalnum() for i in range(x.start, x.end))

        # Each candidate is judged on its own (before merging), so a weak span that only
        # partly overlaps an accepted one, or that hides inside a lower-risk span, still counts.
        weak = [x for x in cands if x.score < c.threshold and uncovered(x)
                and (x.entity in HIGH_RISK or x.entity == "AGE" and over_89(text[x.start:x.end]))]
        weak += [x for x in lower if uncovered(x) and not x.held]
        # A weak guess on an ordinary word with nothing that marks a person ("will return", "Mark tender
        # joints") is not asked about (QA-017).
        weak = [x for x in weak if not (x.entity in NAME_TYPES and weak_common_word(text, x.start, x.end))]
        # A weak guess made only of generic nouns ("employers", "full name", "same code") is not asked
        # about either: fewer items for the reviewer (2026-12-12).
        weak = [x for x in weak if not generic_words(text[x.start:x.end]) or titled(text, x.start)]
        review = [{"kind": "lowercase_name" if x.entity in NAME_TYPES and not any(ch.isupper() for ch in text[x.start:x.end])
                   else "near_miss", "entity": x.entity, "start": x.start, "end": x.end,
                   "score": round(x.score, 3), "sources": sorted(x.sources)}
                  for x in merge_spans(weak)]
        spans, review = second_look(text, spans, review)   # names that are ordinary words (D-43)
        review = [r for r in review if "rules" in r.get("sources", ()) or not generic_words(text[r["start"]:r["end"]]) or titled(text, r["start"])]
        # What reads like clinical text without proof that it is (D-59): asked about, never dropped.
        asked = [(r["start"], r["end"]) for r in review]
        review += [{"kind": "near_miss", "entity": x.entity, "start": x.start, "end": x.end, "score": round(min(x.score, c.threshold), 3),
                    "sources": sorted(x.sources)} for x in merge_spans([x for x in lower if x.held and uncovered(x)])
                   if not any(a <= x.start and x.end <= b for a, b in asked)]
        for sp in spans:                                    # "Robert" and "Heart", which the rules for clinical words took off
            if sp.entity in NAME_TYPES and (end := surname_left_out(text, sp.start, sp.end)) > sp.end and not any(
                    o.start < end and sp.end < o.end for o in spans if o is not sp):
                review = [r for r in review if not (sp.end <= r["start"] and r["end"] <= end)]
                sp.end = end
        review = _apart(text, spans, review)
        taken = [(sp.start, sp.end) for sp in spans] + [(r["start"], r["end"]) for r in review]
        review += identifying_details(text, taken)          # details that identify without a name (QA-009)
        return spans, review + errors

    def detect(self, text: str) -> list[Span]:
        return self.detect_with_review(text)[0]

    # -- transformation --------------------------------------------------------
    def transform(self, text: str, spans: list[Span], group_id: str,
                  doc_id: str | None = None, review: Iterable[dict] = ()) -> tuple[str, list[Replacement], list[tuple[int, int]]]:
        """The text with every span replaced. An age over 89 that is only asked about (`review`) withholds the years too."""
        ages = [(s.start, s.end) for s in spans if s.entity == "AGE"] + [(r["start"], r["end"]) for r in review if r["entity"] == "AGE"]
        age_over_89 = any(over_89(text[a:b]) for a, b in ages)
        out, reps, protected = [], [], []
        cursor = pos = 0
        for s in spans:
            out.append(text[cursor:s.start])
            pos += s.start - cursor
            # Linked name variants share the full name's vault token; the research-only surrogate
            # mode keeps its own part-wise name consistency.
            value = s.canonical if s.canonical and self.config.mode == "tokenize" else text[s.start:s.end]
            rep = self.transformer.replace(s.entity, value, group_id, age_over_89, doc_id)
            rep.start, rep.end = s.start, s.end
            reps.append(rep)
            out.append(rep.new_text)
            if rep.action != "keep":      # kept text (a state, an age under 90) stays open to verification
                protected.append((pos, pos + len(rep.new_text)))
            pos += len(rep.new_text)
            cursor = s.end
        out.append(text[cursor:])
        return "".join(out), reps, protected

    def _scan_output(self, analyzer, output: str, protected: list[tuple[int, int]], floor: float,
                     verifier: str) -> list[dict]:
        hits = []
        clinical, inserted = clinical_ranges(output), Covered(protected)
        for r in refine(output, raw_results(analyzer, output), clinical):
            if r.score < floor:
                continue
            if inside(clinical, *_trim(output, r.start, r.end), output):
                continue                          # "5/5 strength" left as written is not a finding (D-43)
            ent = to_canonical(r.entity_type)
            if ent is None:
                continue
            s, e = _trim(output, r.start, r.end)
            if e <= s:
                continue
            ent = retype(ent, output[s:e])       # the same type corrections as detection
            if ent in NAME_TYPES or ent in ("ORGANIZATION", "HOSPITAL", "CITY", "LOCATION"):
                s, e = trim_name(output, s, e, place=ent not in NAME_TYPES)   # "Iris coloboma OS" -> "Iris", as in detection
            if ent in _KEEP_TYPES:
                continue
            context = contextual_span(output, s, e, ent)
            if context is None:
                continue
            s, ent = context
            # Keep only the parts of the finding that are not inserted replacements.
            near = inserted.within(s, e)
            outside = "".join(ch if not any(ps <= i < pe for ps, pe in near) else " "
                              for i, ch in zip(range(s, e), output[s:e]))
            outside = _TAG.sub(" ", outside)
            if not any(ch.isalnum() for ch in outside):
                continue
            frag = output[s:e]
            if self._allowed(outside):
                continue                  # the same allow list as detection (clinical abbreviations)
            if not is_held(r) and not _plausible(ent, outside.strip(), allow_lower=ent in NAME_TYPES):
                continue
            if everyday_word(output, s, e, ent) or table_label(output, s, e, ent) or not is_held(r) and (
                    ent in NAME_TYPES and r.score < self.config.threshold and weak_common_word(output, s, e)
                    or (ent in NAME_TYPES or ent == "ORGANIZATION") and used_as_word(output, s, e)):
                continue                  # "insurance", a pet's name: the same second look as detection, and what is held is asked
            if ent == "AGE" and not over_89(frag):
                continue
            if self.config.mode in ("safe_harbor", "tokenize") and ent == "ZIP" and frag.endswith("**"):
                continue
            hits.append({"entity": ent, "start": s, "end": e, "text": frag, "score": round(float(r.score), 2),
                         "verifier": verifier, "engine": _engine_of(r)})
        return hits

    def residual(self, output: str, protected: list[tuple[int, int]]) -> list[dict]:
        """Verify the output. Rules always (if enabled); the verifier model when configured."""
        hits = []
        if self._residual_analyzer:
            hits += self._scan_output(self._residual_analyzer, output, protected, 0.5, "rules")
        if self._verifier:
            seen = {(h["start"], h["end"]) for h in hits}
            for h in self._scan_output(self._verifier, output, protected, self.config.threshold, "model"):
                if (h["start"], h["end"]) not in seen:
                    hits.append(h)
        return sorted(hits, key=lambda h: h["start"])

    @staticmethod
    def release_gate(residual: list[dict], review: list[dict], blocks: dict[str, int] | None = None) -> dict:
        """The gate dict of one note: reason counts from verification findings, review items and
        blocks, and the status `deid.release.release_gate` decides from them."""
        reasons: dict[str, int] = {}
        for h in residual:
            key = f"residual_{h['verifier']}"
            reasons[key] = reasons.get(key, 0) + 1
        for r in review:
            reasons[r["kind"]] = reasons.get(r["kind"], 0) + 1
        for key, count in (blocks or {}).items():
            reasons[key] = reasons.get(key, 0) + count
        return {"status": release_gate(reasons, blocks).value, "reasons": reasons}

    # -- orchestration -----------------------------------------------------------
    def process(self, text: str, group_id: str = "default", doc_id: str = "doc") -> DeidResult:
        t0 = time.perf_counter()
        removed, index_map = 0, None
        if self.config.normalize:
            text, removed, index_map = normalize_text(text)
        spans, review = link_names(text, *self.detect_with_review(text))
        t1 = time.perf_counter()
        output, reps, protected = self.transform(text, spans, group_id, doc_id, review)
        residual = self.residual(output, protected)
        gate = self.release_gate(residual, review)
        t2 = time.perf_counter()
        counts: dict[str, int] = {}
        for r in reps:
            counts[r.entity] = counts.get(r.entity, 0) + 1
        audit = {
            "doc_id": doc_id,
            "mode": self.config.mode,
            "engines": list(self.config.engines),
            "threshold": self.config.threshold,
            "chars": len(text),
            "entities_found": len(spans),
            "by_entity": counts,
            "residual_findings": len(residual),
            "review_items": len(review),
            "gate": gate["status"],
            "gate_reasons": gate["reasons"],
            "verify_engines": list(self.config.verify_engines),
            "invisible_chars_removed": removed,
            "detect_ms": round((t1 - t0) * 1000, 1),
            "total_ms": round((t2 - t0) * 1000, 1),
            # Keyed fingerprints only; raw PHI is never written to the audit record.
            "spans": [{"entity": s.entity, "safe_harbor": SAFE_HARBOR_CATEGORY.get(s.entity),
                       "start": s.start, "end": s.end, "score": round(s.score, 3),
                       "sources": sorted(s.sources), "evidence": {k: round(v, 3) for k, v in s.evidence.items()},
                       "action": r.action,
                       "fingerprint": self.transformer.fingerprint(s.entity, text[s.start:s.end])}
                      for s, r in zip(spans, reps)],
        }
        text_as_written = output if index_map is None else index_map.rewrite(
            (r.start, r.end, None if r.action == "keep" else r.new_text) for r in reps)
        return DeidResult(text_as_written, spans, reps, residual, audit, source=text, review=review, gate=gate,
                          index_map=index_map, plain=output)


def _apart(text: str, spans: list[Span], review: list[dict]) -> list[dict]:
    """
    The questions of a line so that no two items share a character: each item writes one code, and Restore names
    puts each name back once.

    Args:
        text (str): The line.
        spans (list[Span]): What is replaced without a question.
        review (list[dict]): What is to be asked about.

    Returns:
        list[dict]: Questions that overlap each other as one, over all they cover (a name before another type);
        of a question that reaches over a replaced item, what lies outside it. Nothing found is let go but the
        "'s" after a name.
    """
    joined: list[dict] = []
    for r in sorted(review, key=lambda r: (r["start"], -r["end"])):
        last = joined[-1] if joined else None
        if last is None or r["start"] >= last["end"]:
            joined.append(dict(r))
            continue
        if r["entity"] in NAME_TYPES and last["entity"] not in NAME_TYPES:
            last["entity"] = r["entity"]
        last["end"] = max(last["end"], r["end"])
        last["score"] = max(last["score"], r["score"])
        last["sources"] = sorted({*last["sources"], *r["sources"]})
    out = []
    for r in joined:
        at = r["start"]
        replaced = sorted((s for s in spans if s.start < r["end"] and r["start"] < s.end), key=lambda s: s.start)
        for s in [*replaced, None]:
            stop = r["end"] if s is None else s.start
            start, end = _trim(text, at, stop) if stop > at else (at, at)
            if (start, end) == (r["start"], r["end"]):
                out.append(r)
            elif any(ch.isalnum() for ch in text[start:end]) and not _POSSESSIVE.fullmatch(text[at:stop].strip()):
                out.append({**r, "start": start, "end": end})
            at = r["end"] if s is None else max(at, s.end)
    return out


def _named(text: str, spans: list[Span]) -> list[Named]:
    """Every name of one text with what stands around it (deid/people.py)."""
    names, numbers = {}, []
    for n, s in enumerate(spans):
        line = text.count("\n", 0, s.start)
        if s.entity in NAME_TYPES:
            place = place_of(text, s.start, s.end)
            names[str(n)] = (line, s.start, s.end, Named(s.entity, text[s.start:s.end], (0, s.start), False, place.kin, place.own,
                                                         place.alias, place.title))
        elif number := number_beside(s.entity, text, s.start, s.end):
            numbers.append((line, s.start, number))
    return list(with_numbers(names, numbers).values())


def link_names(text: str, spans: list[Span], review: list[dict]) -> tuple[list[Span], list[dict]]:
    """Single-text form of name propagation (deid/names.py): link detected name variants to the
    full name, and replace further capitalized mentions of known name parts. A part that is also
    a common word is added as a review item instead."""
    for s in spans:                          # a name after "daughter", "husband", ... is a relative, after "Dr." a doctor
        place = place_of(text, s.start, s.end)
        if s.entity == "PATIENT" and never_the_patient(place):
            s.entity = "PERSON"
        elif s.entity in NAME_TYPES and place.doctor:
            s.entity = "DOCTOR"
    for r in review:
        if r["entity"] == "PATIENT" and never_the_patient(place_of(text, r["start"], r["end"])):
            r["entity"] = "PERSON"
    index = NameIndex.of(_named(text, spans))

    def who(category: str, start: int, end: int) -> tuple[tuple[str, str] | None, bool]:
        """(type, full name) of who is meant there, or None; and whether that has to be asked."""
        place = place_of(text, start, end)
        mention = mention_of(category, place, text[start:end])
        key, unclear = index.who(mention, text[start:end], (0, start), place.kin)
        return index.resolve(key, mention) if key else None, unclear

    if not index:
        return spans, review
    linked = []
    for s in spans:
        if known_as_person(s.entity, s.sources, text[s.start:s.end], text, s.start, index):
            s.entity = "PERSON"                  # "MacDougall" read as a town after "Maeve MacDougall"
        person, unclear = who(s.entity, s.start, s.end) if s.entity in NAME_TYPES else (None, False)
        if person:
            s.entity, s.canonical = person
        if unclear:                              # the patient or a relative of that very name: asked
            review.append({"kind": "near_miss", "entity": "PERSON", "start": s.start, "end": s.end, "score": s.score,
                           "sources": sorted(s.sources)})
        else:
            linked.append(s)
    spans, kept_review = linked, []
    for r in review:                         # a model's low-confidence guess on a known name part
        weak = r["entity"] in NAME_TYPES and promotable(text[r["start"]:r["end"]], text, r["start"])
        person = who(r["entity"], r["start"], r["end"])[0] if weak else None
        if person is None:
            kept_review.append(r)
            continue
        sources = set(r["sources"]) | {"propagation"}
        spans.append(Span(r["start"], r["end"], person[0], 0.8, sources, {k: 0.8 for k in sources}, person[1]))
    review = kept_review
    taken = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    for start, end, review_only in index.mentions(text):
        if any(a < end and start < b for a, b in taken):
            continue
        person, unclear = who("PERSON", start, end)
        if person and len(name_key(person[1])) == 1 and inside(clinical_ranges(text), start, end + 1):
            continue                             # "Parkinson's clinic" after "Dr. Parkinson": the disease
        entity, canonical = person or ("PERSON", None)
        if review_only or unclear:
            review.append({"kind": "near_miss", "entity": entity, "start": start, "end": end,
                           "score": 0.25, "sources": ["propagation"]})
        else:
            spans.append(Span(start, end, entity, 0.8, {"propagation"}, {"propagation": 0.8}, canonical))
        taken.append((start, end))
    spans.sort(key=lambda s: s.start)
    return spans, review


def span_dicts(spans: list[Span]) -> list[dict]:
    return [{**asdict(s), "sources": sorted(s.sources)} for s in spans]
