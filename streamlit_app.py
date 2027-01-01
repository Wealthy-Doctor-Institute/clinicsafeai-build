"""Streamlit front end for the PHI de-identification service.

Run locally:      streamlit run streamlit_app.py                      (DEID_ENV=development, no sign-in)
Run in Azure:     container image, DEID_ENV=production      (Entra ID sign-in via Container Apps)

Security behavior (production):
* No page content is rendered until the caller is authenticated by the platform and holds
  the user or admin app role (deid.security.authorize). Deny by default.
* Every sign-in, denial, processing run, raw-value view and download emits a structured
  audit event without PHI (deid.audit).
* Sessions expire after DEID_IDLE_TIMEOUT_MIN minutes without interaction. A background
  timer triggers the expiry even if the user never returns, and the expiry run ends
  normally so Streamlit discards all widget state (including the note text).
* The submitting user sees their own note highlighted. The findings table's column of
  original values is shown only to the admin role, only when DEID_ALLOW_RAW_VIEW is enabled;
  it resets on every run and each enabling is audited.
* Any exception in the page is reported as a reference id; only its type is logged.
"""

from __future__ import annotations

import html
import io
import json
import logging
import os
import time
import warnings
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

warnings.filterwarnings("ignore")
for _name in ("transformers", "huggingface_hub", "presidio-analyzer", "gliner", "gliner2"):
    logging.getLogger(_name).setLevel(logging.ERROR)

from deid import DeidConfig, Deidentifier, __version__  # noqa: E402
from deid import audit  # noqa: E402
from deid.release import batch_folder, download_allowed, gate_status  # noqa: E402
from deid.security import ConfigError, authorize, can_view_raw, load_settings  # noqa: E402
from deid.taxonomy import SAFE_HARBOR_CATEGORY  # noqa: E402

ROOT = Path(__file__).parent
SAMPLE = (ROOT / "samples" / "rheum_followup.txt").read_text()

ENGINE_INFO = {
    "rules": "Clinical regex + Presidio patterns (deterministic, always on)",
    "spacy": "spaCy en_core_web_lg NER (general-purpose)",
    "gliner2": "Fastino GLiNER2-PII, 205M, Apache-2.0, CPU",
    "nvidia": "NVIDIA GLiNER-PII, 570M, NVIDIA Open Model License",
    "openmed": "OpenMed clinical PII model, 44M, Apache-2.0, CPU",
    "ahds": "Azure Health Data Services TAG (remote, requires AHDS_ENDPOINT)",
}
MODE_INFO = {
    "safe_harbor": "Tags identifiers; dates to year; ZIP to 3 digits (000 if restricted); ages over 89 to 90+.",
    "surrogate": "Realistic consistent surrogates; one date shift per patient group. Requires Expert Determination for external release.",
    "tag": "Replaces every identifier with its type label.",
}
COLORS = {"A": "#f4c7c3", "B": "#fce8b2", "C": "#b7e1cd", "D": "#c9daf8", "E": "#c9daf8", "F": "#c9daf8",
          "G": "#e6b8af", "H": "#e6b8af", "I": "#e6b8af", "J": "#e6b8af", "K": "#e6b8af", "L": "#e6b8af",
          "M": "#e6b8af", "N": "#d9d2e9", "O": "#d9d2e9", "P": "#d9d2e9", "R": "#ead1dc", None: "#e0e0e0"}

st.set_page_config(page_title="PHI De-identification", layout="wide")


# ---------------------------------------------------------------------------- gate
@st.cache_resource
def get_settings():
    return load_settings()


try:
    SETTINGS = get_settings()
except ConfigError as exc:
    audit.event("config_error", outcome="refused", reason=str(exc), app_version=__version__)
    st.error("The service is not configured safely and has been stopped. An administrator has been notified "
             "through the audit log.")
    st.stop()

ss = st.session_state
if "session_id" not in ss:
    ss.session_id = audit.new_id()

decision = authorize(st.context.headers, SETTINGS)
if not decision.allowed:
    if not ss.get("denied_logged"):
        p = decision.principal
        audit.event("access_denied", outcome="denied", reason=decision.reason, session_id=ss.session_id,
                    user_id=p.user_id if p else None, user_name=p.name if p else None, env=SETTINGS.env)
        ss.denied_logged = True
    st.error("Access denied. Your account is not assigned to this application. Contact the privacy officer.")
    st.stop()

USER = decision.principal
WHO = {"user_id": USER.user_id, "user_name": USER.name, "session_id": ss.session_id}
IDLE_SECONDS = SETTINGS.idle_timeout_min * 60
EXPIRED_MSG = "Your session expired after inactivity and its data was cleared. Reload the page to continue."


def expire_if_idle() -> bool:
    """Return True when the session is (now) expired. Clears every session key except the id.

    The caller must let the script run END NORMALLY after this (no st.stop): Streamlit drops
    the state of widgets that were not rendered only when a run completes, so returning
    normally is what removes the note text and uploads from server memory.
    """
    if ss.get("expired"):
        return True
    last = ss.get("last_activity")
    if last is not None and time.monotonic() - last > IDLE_SECONDS:
        audit.event("idle_timeout", idle_minutes=round((time.monotonic() - last) / 60, 1), **WHO)
        for k in list(ss.keys()):
            if k != "session_id":
                del ss[k]
        ss.expired = True
        return True
    return False


@st.fragment(run_every=30)
def idle_watch():
    """Client-driven timer: re-runs the whole app once the idle limit passes, even with no user input.
    It reads, but never updates, last_activity."""
    last = ss.get("last_activity")
    if last is not None and time.monotonic() - last > IDLE_SECONDS:
        st.rerun(scope="app")


st.markdown("""
<style>
.deid-box {border:1px solid #d0d7de; border-radius:6px; padding:12px 14px; background:#fafbfc;
           font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:13px; line-height:1.65;
           white-space:pre-wrap; max-height:560px; overflow:auto; color:#1f2328}
.deid-box mark {border-radius:3px; padding:0 2px; color:#1f2328}
.deid-box mark sup {font-size:9px; font-weight:600; margin-left:2px; color:#57606a}
.deid-box .kept {background:none; border-bottom:2px dotted #8c959f}
</style>""", unsafe_allow_html=True)


@st.cache_resource(show_spinner="Loading detection engines...")
def get_deid(engines: tuple[str, ...], mode: str, threshold: float, secret: str,
             verify: tuple[str, ...] = ()) -> Deidentifier:
    return Deidentifier(DeidConfig(engines=engines, mode=mode, threshold=threshold, secret=secret,
                                   verify_engines=verify))


def highlight(text: str, result) -> str:
    out, cur = [], 0
    for span, rep in zip(result.spans, result.replacements):
        out.append(html.escape(text[cur:span.start]))
        cat = SAFE_HARBOR_CATEGORY.get(span.entity)
        frag = html.escape(text[span.start:span.end])
        tip = html.escape(f"{span.entity} | score {span.score:.2f} | {', '.join(sorted(span.sources))} | {rep.action}")
        if rep.action == "keep":
            out.append(f'<mark class="kept" title="{tip}">{frag}</mark>')
        else:
            out.append(f'<mark style="background:{COLORS.get(cat, "#e0e0e0")}" title="{tip}">{frag}<sup>{span.entity}</sup></mark>')
        cur = span.end
    out.append(html.escape(text[cur:]))
    return f'<div class="deid-box">{"".join(out)}</div>'


def output_box(result) -> str:
    out, cur, text = [], 0, result.plain
    for r in sorted(result.residual, key=lambda x: x["start"]):
        out.append(html.escape(text[cur:r["start"]]))
        out.append(f'<mark style="background:#ff8182" title="Residual {r["entity"]}">{html.escape(text[r["start"]:r["end"]])}</mark>')
        cur = r["end"]
    out.append(html.escape(text[cur:]))
    return f'<div class="deid-box">{"".join(out)}</div>'


def report_error(exc: Exception) -> None:
    ref = audit.new_id()[:12]
    audit.event("processing_error", outcome="error", error_type=type(exc).__name__, request_id=ref, **WHO)
    st.error(f"Processing failed. Reference {ref}. No details are shown to protect patient data.")


def run_safely(fn, *args, **kwargs):
    """Run a processing step. On failure, log only the exception type and show a reference id."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        report_error(exc)
        st.stop()


def log_download(kind: str, acknowledged: bool | None = None):
    audit.event("download", reason=kind, acknowledged=acknowledged, **WHO)




def page() -> None:
    """Everything a signed-in, authorized, non-expired user sees."""
    allowed = [e for e in SETTINGS.allowed_engines if e != "ahds" or os.getenv("AHDS_ENDPOINT")]
    with st.sidebar:
        st.caption(f"Signed in as **{USER.name}**" + (" (local development, no sign-in)" if USER.dev else ""))
        if SETTINGS.production:
            st.markdown("[Sign out](/.auth/logout)")
        st.header("Configuration")
        engines = st.multiselect("Detection engines", allowed,
                                 default=[e for e in SETTINGS.default_engines if e in allowed])
        if "rules" not in engines:
            engines = ["rules", *engines]
            st.caption("The rules engine is always on.")
        for e in engines:
            st.caption(f"{e}: {ENGINE_INFO[e]}")
        mode = st.radio("Transformation", list(MODE_INFO), format_func=lambda m: m.replace("_", " ").title())
        st.caption(MODE_INFO[mode])
        threshold = st.slider("Model confidence threshold", 0.05, 0.95, 0.30, 0.05,
                              help="Lower favors recall (fewer missed identifiers). 0.3 is the validated default.")
        group_id = st.text_input("Patient group ID", "patient-001",
                                 help="Notes sharing a group ID get the same date shift and surrogates. "
                                      "Use an internal pseudonymous ID, never an MRN or name.")
        if SETTINGS.production:
            secret = SETTINGS.secret
        else:
            secret = st.text_input("Surrogate key (development only)", SETTINGS.secret, type="password")
        st.divider()
        st.caption(f"Version {__version__} · {SETTINGS.env}. Output is de-identified under HIPAA only within the "
                   "validated, documented process. Report residual findings to the privacy officer.")

    st.title("PHI De-identification")
    tab_single, tab_batch, tab_eval, tab_about = st.tabs(["Single note", "Batch", "Evaluation", "How it works"])

    # ---------------------------------------------------------------------------- single
    with tab_single:
        text = st.text_area("Clinical note", SAMPLE, height=260, key="note_text")
        if st.button("De-identify", type="primary"):
            ss.raw_toggle = False            # original values are never carried over to a new note
            deid = run_safely(get_deid, tuple(sorted(engines)), mode, threshold, secret, SETTINGS.verify_engines)
            res = run_safely(deid.process, text, group_id=group_id, doc_id="ui")
            ss.last = (res.source, res)
            ss.result_id = audit.new_id()      # acknowledgment widgets are keyed to this result
            audit.event("deidentify", outcome="ok", documents=1,
                        **audit.from_result(res.audit, SETTINGS.audit_fingerprints), **WHO)

        if "last" in ss:
            src, res = ss.last
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Identifiers transformed", sum(r.action != "keep" for r in res.replacements))
            m2.metric("Retained (permitted)", sum(r.action == "keep" for r in res.replacements))
            m3.metric("Residual findings", len(res.residual))
            m4.metric("Latency", f"{res.audit['total_ms']:,.0f} ms")
            status = gate_status(res)
            reasons = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in res.gate.get("reasons", {}).items())
            if status == "PASS":
                st.success("Release gate: PASS. Verification found no remaining identifiers and no near misses.")
            elif status == "BLOCK":
                # Fail closed (invariant 7): a detector error, timeout or unsupported content blocks
                # release. No acknowledgement can unlock the download.
                st.error(f"Release gate: BLOCK ({reasons}). The output cannot be downloaded. Run the note again; "
                         "if it keeps failing, contact support.")
            if status != "PASS":
                if status == "REVIEW":
                    st.warning(f"Release gate: REVIEW ({reasons}). Check the items below before using the output.")
                rows = [{"check": "verification finding", "type": h["entity"], "found by": h["verifier"],
                         "text in output": h["text"], "score": h["score"]} for h in res.residual]
                rows += [{"check": "near miss (below threshold)", "type": r["entity"],
                          "found by": ", ".join(r["sources"]), "text in note": src[r["start"]:r["end"]],
                          "score": r["score"]} for r in res.review]
                st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

            c1, c2 = st.columns(2)
            with c1:
                st.subheader("Detected PHI")
                st.markdown(highlight(src, res), unsafe_allow_html=True)
            with c2:
                st.subheader("De-identified output")
                if status == "BLOCK":
                    st.info("Not shown: the release gate blocked this result.")
                else:
                    st.markdown(output_box(res), unsafe_allow_html=True)

            st.subheader("Findings")
            show_raw = False
            if can_view_raw(USER, SETTINGS):
                show_raw = st.toggle("Show original values (admin, audited)", value=False, key="raw_toggle",
                                     on_change=lambda: ss.raw_toggle and audit.event("raw_view", outcome="shown", **WHO))
            df = pd.DataFrame(res.findings_table(src if show_raw else None))
            if not df.empty:
                df["sources"] = [", ".join(sorted(s.sources)) for s in res.spans]
                df["score"] = [round(s.score, 2) for s in res.spans]
            st.dataframe(df, width="stretch", hide_index=True)

            needs_ack = status == "REVIEW"
            acked = False
            if needs_ack:
                acked = st.checkbox("I reviewed the flagged items and the output is safe to use",
                                    value=False, key=f"ack_{ss.get('result_id', 'none')}")
            d1, d2 = st.columns(2)
            d1.download_button("Download de-identified text", res.text if download_allowed(status, acked) else "",
                               file_name="deidentified.txt", disabled=not download_allowed(status, acked),
                               on_click=log_download, args=("text_" + status.lower(), acked if needs_ack else None))
            record = {k: v for k, v in res.audit.items() if SETTINGS.audit_fingerprints or k != "spans"}
            d2.download_button("Download processing record (JSON, no raw PHI)", json.dumps(record, indent=2),
                               file_name="processing_record.json", mime="application/json",
                               on_click=log_download, args=("record",))
        else:
            st.info("Paste a note (or keep the synthetic sample) and select De-identify.")

    # ---------------------------------------------------------------------------- batch
    with tab_batch:
        st.write("Upload .txt notes. Files are processed in memory and never written to disk; results return as a zip.")
        files = st.file_uploader("Notes", type=["txt"], accept_multiple_files=True, key="uploads")
        same_patient = st.checkbox("All files belong to one patient group (shared date shift and surrogates)", value=False)
        include_review = st.checkbox("Include files that need review in the zip (I will review each before use)",
                                     value=False, key="batch_include_review")
        if files and st.button("Run batch", type="primary"):
            deid = run_safely(get_deid, tuple(sorted(engines)), mode, threshold, secret, SETTINGS.verify_engines)
            buf, rows, records = io.BytesIO(), [], []
            prog = st.progress(0.0)
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for i, f in enumerate(files):
                    t = f.read().decode("utf-8", errors="replace")
                    doc_ref = f"doc-{i + 1:04d}"
                    r = run_safely(deid.process, t, group_id=group_id if same_patient else doc_ref, doc_id=doc_ref)
                    folder = batch_folder(gate_status(r), include_review)
                    if folder:
                        z.writestr(f"{folder}/{doc_ref}.txt", r.text)
                    rec = {k: v for k, v in r.audit.items() if SETTINGS.audit_fingerprints or k != "spans"}
                    rec["residual"] = [{k: v for k, v in x.items() if k != "text"} for x in r.residual]
                    records.append(json.dumps(rec))
                    rows.append({"document": doc_ref, "gate": gate_status(r), "identifiers": r.audit["entities_found"],
                                 "verification findings": len(r.residual), "near misses": len(r.review),
                                 "ms": r.audit["total_ms"]})
                    prog.progress((i + 1) / len(files))
                z.writestr("processing_records.jsonl", "\n".join(records) + "\n")
            flagged = sum(r["verification findings"] for r in rows)
            passed = sum(r["gate"] == "PASS" for r in rows)
            audit.event("batch", outcome="ok", documents=len(files), residual_findings=flagged, mode=mode,
                        engines=sorted(engines), threshold=threshold, passed_gate=passed,
                        needs_review=len(rows) - passed, verify_engines=list(SETTINGS.verify_engines),
                        acknowledged=include_review if passed < len(rows) else None, **WHO)
            st.caption("Output files are numbered (doc-0001...) because file names can contain patient names. "
                       "Files that passed the automated checks are in passed_checks/; nobody has approved them. Files that need review are left out "
                       "unless you ticked the box to include them; then they are in needs_review/.")
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
            blocked = sum(r["gate"] == "BLOCK" for r in rows)
            if blocked:
                st.error(f"{blocked} of {len(rows)} document(s) were blocked by the release gate and are not in "
                         "the zip. Run them again; if they keep failing, contact support.")
            if passed + blocked < len(rows):
                where = "are in needs_review/ in the zip" if include_review else "were left out of the zip"
                st.warning(f"{len(rows) - passed - blocked} of {len(rows)} document(s) need review and {where}. "
                           "Only files in passed_checks/ passed the automated checks.")
            st.download_button("Download results (zip)", buf.getvalue(), file_name="deid_batch.zip",
                               mime="application/zip", on_click=log_download, args=("batch_zip", include_review if passed < len(rows) else None))

    # ---------------------------------------------------------------------------- evaluation
    with tab_eval:
        report = ROOT / "reports" / "benchmark_synthetic.md"
        if report.exists():
            st.markdown(report.read_text())
        st.caption("Synthetic results are an upper bound. Validate on human-annotated notes from your own EHR "
                   "(python -m deid.cli evaluate --jsonl annotated.jsonl) before relying on the output.")
        if USER.has(SETTINGS.admin_role):
            n = st.number_input("Quick run: synthetic notes", 4, 100, 8, 4)
            if st.button("Run quick evaluation with current engines"):
                from deid.evaluate import evaluate
                from deid.synth import SyntheticCorpus
                with st.spinner("Evaluating on synthetic notes..."):
                    r = run_safely(evaluate, SyntheticCorpus(99).generate(int(n)), tuple(sorted(engines)),
                                   threshold=threshold)
                audit.event("evaluation", outcome="ok", documents=int(n), engines=sorted(engines), **WHO)
                st.json(r.row())
                st.dataframe(pd.DataFrame([{"type": k, "strict_recall": v} for k, v in r.recall_by_type.items()]),
                             hide_index=True)

    # ---------------------------------------------------------------------------- about
    with tab_about:
        doc = ROOT / "docs" / "how_it_works.md"
        st.markdown(doc.read_text() if doc.exists() else "See README.md")


# ---------------------------------------------------------------------------- run
if expire_if_idle():
    st.warning(EXPIRED_MSG)            # the run ends normally here, releasing all widget state
else:
    ss.last_activity = time.monotonic()
    if not ss.get("start_logged"):
        audit.event("session_start", outcome="allowed", roles=sorted(USER.roles), env=SETTINGS.env,
                    app_version=__version__, **WHO)
        ss.start_logged = True
    idle_watch()
    try:
        page()
    except Exception as exc:  # noqa: BLE001  (st.stop/st.rerun are BaseException and pass through)
        report_error(exc)
