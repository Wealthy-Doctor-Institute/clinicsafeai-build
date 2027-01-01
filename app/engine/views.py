"""What the review screen shows of a file: its units, its items and where they stand (contract `View`).

Patient data: the answer goes to the screen only and is never kept or logged."""

from __future__ import annotations

from dataclasses import asdict

from contracts import CoveredArea
from deid.remember import ordinary_word, replace_ok

from .jobs import Job


def view_json(job: Job, page_boxes: list[tuple]) -> dict:
    """
    The review view of a file.

    Args:
        job (Job): A checked job.
        page_boxes (list[tuple]): (finding_id, page, box) of each item drawn on a page.

    Returns:
        dict: A `View` of the API contract.
    """
    by_unit: dict[str, list] = {}
    for finding in job.result.findings:
        by_unit.setdefault(finding.unit_id, []).append(finding)
    units = []
    for unit in job.doc.units:
        findings = sorted(by_unit.get(unit.unit_id, []), key=_order)
        redacted = job.result.redacted_units.get(unit.unit_id, "")
        units.append({
            "unit_id": unit.unit_id, "locator": asdict(unit.locator), "hidden": unit.hidden,
            "original": unit.text, "redacted": redacted,
            "highlights_original": [highlight(f, f.start, f.end, unit.text) for f in findings],
            "highlights_redacted": redacted_highlights(unit.text, redacted, findings),
        })
    return {"units": units,
            "pages": [{"number": p.number, "width": p.width, "height": p.height,
                       "marks": [{"kind": k, "box": list(b)} for k, b in p.marks]} for p in job.doc.pages],
            "page_boxes": [{"finding_id": f, "page": n, "box": list(b)} for f, n, b in page_boxes],
            "areas": [area_json(a) for a in job.areas]}


def _order(f) -> tuple:
    """Of two items that start together the longer one is shown, as the engine writes it (`ClinicPrivacyEngine._first`)."""
    return f.start, -f.end, f.category != "WORDING", f.status == "kept_by_user"


def highlight(finding, start: int, end: int, original: str) -> dict:
    """
    One item as the screen shows it.

    Args:
        finding (Finding): The item.
        start (int): Its first character in the pane's text.
        end (int): The character after it.
        original (str): The text of its unit, for what may be remembered of it (D-53).

    Returns:
        dict: A `Highlight` of the API contract.
    """
    value = original[finding.start:finding.end]
    return {"finding_id": finding.finding_id, "start": start, "end": end, "category": finding.category,
            "status": finding.status, "review_reason": finding.review_reason,
            "group": finding.group, "group_size": finding.group_size,
            "ordinary_word": ordinary_word(finding.category, value),
            "can_remember": replace_ok(finding.category, value)}


def redacted_highlights(original: str, redacted: str, findings: list) -> list[dict]:
    """Where each finding shows in the redacted text. `Finding` carries offsets in the original
    text only, so the position is worked out from the text between findings, which is the same in
    both panes; if that fails (invisible characters were removed), the replacement is searched for."""
    out = []
    cursor_original = cursor_redacted = 0
    for f in findings:
        if f.start < cursor_original:
            continue                            # inside an earlier item
        shown = original[f.start:f.end] if f.status == "kept_by_user" else f.replacement
        if not shown:
            if f.category == "WORDING":         # wording that deletes text (D-46)
                cursor_redacted += f.start - cursor_original
                cursor_original = f.end
            continue
        expected = cursor_redacted + max(f.start - cursor_original, 0)
        position = expected if redacted.startswith(shown, expected) else redacted.find(shown, cursor_redacted)
        if position < 0:
            continue
        out.append(highlight(f, position, position + len(shown), original))
        cursor_original, cursor_redacted = f.end, position + len(shown)
    return out


def area_json(area: CoveredArea) -> dict:
    return {"area_id": area.area_id, "page": area.page, "box": list(area.bbox)}
