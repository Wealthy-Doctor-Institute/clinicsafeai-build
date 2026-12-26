"""Summary report as a PDF (R6.1, R6.2; contract 0.2.0 /jobs/{job_id}/report.pdf).

Renders the summary variant of deid.report only, so the PDF carries no original value, token,
file name or job id. Standard library only: a small PDF 1.4 writer with the built-in Helvetica
fonts (no font files, no third-party package, nothing fetched). Text is limited to Latin-1;
anything else is replaced, which can only affect labels, never patient data (there is none).
"""

from __future__ import annotations

from datetime import datetime

PAGE_W, PAGE_H = 612, 792            # US Letter, points
MARGIN = 54
LINE = 14

_LABELS = {
    "PATIENT": "Patient name", "DOCTOR": "Clinician name", "PERSON": "Other person's name", "USERNAME": "Username",
    "DATE": "Date", "AGE": "Age over 89", "SSN": "Social Security number", "MRN": "Medical record number",
    "HEALTH_PLAN": "Health plan number", "ACCOUNT": "Account number", "LICENSE": "Licence or certificate number",
    "VEHICLE": "Vehicle identifier", "DEVICE": "Device identifier", "BIOMETRIC": "Biometric identifier",
    "ID": "Other identifying detail", "STREET": "Street address", "CITY": "City or town", "ZIP": "ZIP code",
    "LOCATION": "Place", "HOSPITAL": "Hospital or clinic", "ORGANIZATION": "Employer or organization",
    "STATE": "State", "COUNTRY": "Country", "PHONE": "Phone number", "FAX": "Fax number", "EMAIL": "Email address",
    "URL": "Web address", "IP": "IP address", "PROFESSION": "Occupation",
}
_ACTIONS = {"tokenized": "Replaced with a code", "generalized": "Shortened",
            "tagged": "Hidden, needs your check", "kept_permitted": "Kept (allowed by Safe Harbor)"}
_SHORTENED = {"DATE": "Shortened to the year", "AGE": "Shown as 90+", "ZIP": "First 3 digits kept"}
# Who found an item, in plain words (spec 7.3); the models themselves are listed in part 1.
_FOUND_BY = {"rules": "pattern rules", "spacy": "language model", "gliner2": "name model", "nvidia": "name model",
             "openmed": "clinical model", "schema": "file properties", "propagation": "same name elsewhere",
             "reviewer": "you"}


def _how(action: str, category: str) -> str:
    if action == "generalized":
        return _SHORTENED.get(category, _ACTIONS["generalized"])
    return _ACTIONS.get(action, action)


def _found_by(detectors: list[str]) -> str:
    return ", ".join(dict.fromkeys(_FOUND_BY.get(d, d) for d in detectors))
_STATES = {"found_removed": "Found and replaced", "none_detected": "None found",
           "not_checkable_in_text": "Not checkable in text"}
_GATES = {"PASS": "Ready to share", "REVIEW": "Needs your check", "BLOCK": "Can't be shared yet"}
_RULES = {"dates_to_year": "Dates reduced to the year", "age_over_89": "Ages over 89 shown as 90+, year withheld",
          "zip3_restricted_000": "ZIP codes reduced to 3 digits, 000 for small areas",
          "names_joined_across_files": "Names matched to the same person in earlier files, who keep the same code"}
_REASONS = {"low_confidence": "might be identifying", "lowercase_name": "lower-case name",
            "verifier": "found by the second check",
            "download_check": "found in the laid-out download",
            "unsupported_content": "content that can't be read", "timeout": "check took too long",
            "detector_error": "check failed", "export_rescan": "found in a download"}


def _esc(text: str) -> str:
    text = text.encode("latin-1", "replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _when(stamp: str | None) -> str:
    if not stamp:
        return "-"
    try:
        return datetime.fromisoformat(stamp).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return "-"


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


class _Pages:
    def __init__(self) -> None:
        self.pages: list[list[str]] = []
        self._new()

    def _new(self) -> None:
        self.pages.append([])
        self.y = PAGE_H - MARGIN

    def _room(self, lines: int = 1) -> None:
        if self.y - lines * LINE < MARGIN + LINE:
            self._new()

    def text(self, x: float, y: float, text: str, size: float = 10, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        self.pages[-1].append(f"BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({_esc(text)}) Tj ET")

    def line(self, text: str = "", size: float = 10, bold: bool = False, indent: float = 0) -> None:
        self._room()
        if text:
            self.text(MARGIN + indent, self.y, text, size, bold)
        self.y -= LINE if size <= 11 else size + 6

    def heading(self, text: str) -> None:
        self._room(3)
        self.y -= 6
        self.line(text, size=13, bold=True)
        self.pages[-1].append(f"0.8 G {MARGIN} {self.y + LINE - 4:.1f} m {PAGE_W - MARGIN} {self.y + LINE - 4:.1f} l S 0 G")

    def row(self, cells: list[str], widths: list[float], bold: bool = False) -> None:
        self._room()
        x = MARGIN
        for cell, width in zip(cells, widths):
            limit = max(4, int(width / 5.2))
            self.text(x, self.y, cell if len(cell) <= limit else cell[: limit - 1] + "...", 9.5, bold)
            x += width
        self.y -= LINE

    def pdf(self) -> bytes:
        objects: list[bytes] = []
        count = len(self.pages)
        kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(count))
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode())
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        for number, ops in enumerate(self.pages, start=1):
            footer = f"BT /F1 8 Tf {MARGIN} 30 Td (ClinicSafeAI summary report - page {number} of {count}) Tj ET"
            stream = "\n".join([*ops, footer]).encode("latin-1")
            page_obj = 5 + 2 * (number - 1)
            objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page_obj + 1} 0 R >>").encode())
            objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for index, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
        out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        return bytes(out)


def render(report: dict) -> bytes:
    """PDF bytes for a summary report dict (deid.report.build_report, variant "summary")."""
    if report.get("variant") != "summary" or "detailed_only" in report:
        raise ValueError("only the summary report can be written as a PDF")
    p = _Pages()
    doc, acc, release = report["document"], report["accuracy"], report["release"]
    p.line("ClinicSafeAI document report", size=18, bold=True)
    p.line(f"{doc['policy']}  |  Release check: {_GATES.get(release['gate'], release['gate'])}", size=11)
    p.line("This report lists counts and checks only. It contains no patient details, codes or file names.",
           size=9)

    p.heading("1. Document and run")
    p.row(["File type", doc["source_type"].upper()], [170, 330])
    p.row(["Text blocks checked", str(doc["units"])], [170, 330])
    p.row(["Hidden parts checked", f"{doc['hidden_units']} (comments, tracked changes, properties; not shared)"],
          [170, 330])
    p.row(["Checked at", _when(doc["processed_at"])], [170, 330])
    p.row(["Engine version", doc["engine_version"]], [170, 330])
    for m in doc["models"] or [{"name": "rules only", "revision": "", "sha256": ""}]:
        detail = f"{m['name']} {m['revision'][:12]}".strip() + (f" (sha256 {m['sha256'][:12]})" if m["sha256"] else "")
        p.row(["Model", detail], [170, 330])

    p.heading("2. Identified and replaced")
    if not report["identified"]:
        p.line("Nothing identifying was found.")
    else:
        widths = [40, 160, 45, 185, 74]
        p.row(["Ref", "Type", "Count", "How", "Found by"], widths, bold=True)
        for r in report["identified"]:
            p.row([r["safe_harbor_ref"] or "-", _LABELS.get(r["category"], r["category"]), str(r["count"]),
                   _how(r["action"], r["category"]), _found_by(r["detectors"])], widths)
    if report["rules_applied"]:
        p.line()
        p.line("Rules applied: " + "; ".join(_RULES[r] for r in report["rules_applied"]))

    p.heading("3. Accuracy evidence")
    bench = acc["benchmark"]
    if bench["source_file"]:
        p.row(["Benchmark (this version)", f"{_pct(bench['strict_recall'])} of identifiers found, "
               f"{_pct(bench['precision'])} precision"], [170, 330])
        p.row(["", f"{bench['dataset']}; {bench['source_file']}"], [170, 330])
        if new := bench.get("unfamiliar"):
            p.row(["Unfamiliar notes", f"{_pct(new['hidden'])} hidden, {_pct(new['held'])} held for your check, "
                   f"{_pct(new['visible'])} missed; {_pct(new['precision'])} precision"], [170, 330])
            p.row(["", new["dataset"]], [170, 330])
    else:
        p.row(["Benchmark (this version)", "Not measured for this engine version"], [170, 330])
    conf = acc["confidence"]
    p.row(["Confidence", f"threshold {conf['threshold']:.2f}; {conf['low_confidence_count']} low-confidence item(s)"],
          [170, 330])
    ver = acc["verification"]
    reasons = ", ".join(f"{n} {_REASONS.get(k, k)}" for k, n in ver["reasons"].items()) or "no open items"
    p.row(["Second check", f"{_GATES.get(ver['status'], ver['status'])} ({reasons})"], [170, 330])
    rev = acc["reviewer"]
    agreement = "-" if rev["agreement"] is None else _pct(rev["agreement"])
    p.row(["Reviewer corrections", f"{rev['added']} added, {rev['removed']} removed, {rev['kept']} kept; "
           f"agreement {agreement}"], [170, 330])

    p.heading("4. Safe Harbor checks (45 CFR 164.514(b)(2))")
    widths = [30, 300, 120, 54]
    p.row(["Ref", "Identifier", "Result", "Count"], widths, bold=True)
    for c in report["hipaa_checks"]:
        p.row([c["ref"], c["name"], _STATES[c["state"]], str(c["count"])], widths)

    p.heading("5. Release decision")
    p.row(["Release check", _GATES.get(release["gate"], release["gate"])], [170, 330])
    p.row(["Reviewer", release["reviewer"] or "-"], [170, 330])
    p.row(["Approved at", _when(release["approved_at"])], [170, 330])
    p.row(["Attestation", "Confirmed: no remaining information known to identify the patient"
           if release["attestation"] else "Not yet confirmed"], [170, 330])
    return p.pdf()
