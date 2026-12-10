import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Spinner, Working } from "../components/Spinner.tsx";

import { api, ApiError, saveFile } from "../api.ts";
import { copyText } from "../clipboard.ts";
import { CountUp } from "../components/CountUp.tsx";
import { Marked } from "../components/Marked.tsx";
import { PageView } from "../components/PageView.tsx";
import { ReportView } from "../components/ReportView.tsx";
import {
  ADDABLE, AI_REMINDER, ATTESTATION, categoryLabel, family, FAMILY_LABEL, GATE, locatorLabel, reasonWording, reviewWording, STATUS_WORDING, type Family, HIDE, SHOW,
} from "../labels.ts";
import { sliceCodePoints, trimSelection, utf16ToCodePoints } from "../text.ts";
import type { Box, CoveredArea, Highlight, Job, PageBox, PageInfo, Report, UnitView } from "../types.ts";

const NOT_SAVED = "Not saved: the save window was closed. Press the button again to save the file.";

interface Props {
  jobId: string;
  fileName: string;
  session: { reminded: string[]; clipboardNoteSeen: boolean };
  preferredFormat?: string;      // workstation preference (D-35): "same" or a format, used if this file can have it
  clipboardWarning?: boolean;
  onSession: (s: Partial<Props["session"]>) => void;
  onJob: (job: Job) => void;
  onClose: (discarded: boolean) => void;
}

interface Item extends Highlight {
  unit_id: string;
  original: string;
  replacement: string;
}

interface Pending {
  unitId: string;
  start: number;
  end: number;
  text: string;
  at: { left: number; top: number };   // where the box opens, next to the selection
}

// Names of the download formats; the engine says which ones a file has, its own type first (D-33).
const FORMAT_NAMES: Record<string, string> = {
  md: "Markdown (.md)",
  txt: "Plain text (.txt)",
  csv: "Spreadsheet (.csv)",
  xlsx: "Excel workbook (.xlsx)",
  docx: "Word document (.docx)",
  json: "Same structure as your file (.json)",
  pdf: "PDF, looks like the pages (.pdf)",
  png: "Picture (.png)",
  jpg: "Picture (.jpg)",
  tiff: "Picture (.tiff)",
};
const formatsOf = (j: Job | null): string[] => j?.export_formats?.length ? j.export_formats : ["md"];
const PAGE_FORMATS = ["pdf", "png", "jpg", "tiff"];
const PICTURE_FORMATS = ["png", "jpg", "tiff"];      // pictures only; a PDF download is real text on the page's look (D-45)
const TEXT_ONLY = ["md", "txt"];          // formats that take the optional first line
const WORD = /[\p{L}\p{N}@._'’-]/u;       // characters a hovered or clicked word is made of

/** Same table row: cells of one spreadsheet row, or of one row of a Word table. */
const STEPS = ["Check", "Approve", "Share"];

function sameRow(a: UnitView, b: UnitView): boolean {
  const x = a.locator;
  const y = b.locator;
  if (x.kind === "csv_cell" && y.kind === "csv_cell") return x.row === y.row;
  if (x.kind === "xlsx_cell" && y.kind === "xlsx_cell") return x.table === y.table && x.row === y.row;
  return x.kind === "docx_part" && y.kind === "docx_part" && x.part === y.part && x.table != null &&
    x.table === y.table && x.row != null && x.row === y.row;
}

/** Rows of the side-by-side view: one per text block, or one per table row. */
function groupUnits(units: UnitView[]): { key: string; label: string; units: UnitView[] }[] {
  const rows: { key: string; label: string; units: UnitView[] }[] = [];
  for (const u of units) {
    const last = rows[rows.length - 1];
    if (last && sameRow(last.units[0], u)) {
      last.units.push(u);
    } else {
      rows.push({ key: u.unit_id, label: locatorLabel(u.locator), units: [u] });
    }
  }
  return rows;
}

/** The text position under the pointer, in browsers with either caret API. */
function caretAt(x: number, y: number): { node: Node; offset: number } | null {
  const d = document as Document & {
    caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
    caretRangeFromPoint?: (x: number, y: number) => Range | null;
  };
  if (d.caretPositionFromPoint) {
    const p = d.caretPositionFromPoint(x, y);
    return p ? { node: p.offsetNode, offset: p.offset } : null;
  }
  const r = d.caretRangeFromPoint?.(x, y);
  return r ? { node: r.startContainer, offset: r.startOffset } : null;
}

/** The word of the original text under the pointer, as a DOM range, or null over an item or a gap. */
function wordAt(x: number, y: number): Range | null {
  const at = caretAt(x, y);
  if (!at || at.node.nodeType !== Node.TEXT_NODE) return null;
  const parent = at.node.parentElement;
  if (!parent || parent.tagName === "MARK" || !parent.closest(".cell.orig [data-unit]")) return null;
  const text = at.node.textContent ?? "";
  let start = at.offset;
  let end = at.offset;
  while (start > 0 && WORD.test(text[start - 1])) start--;
  while (end < text.length && WORD.test(text[end])) end++;
  while (end > start && /[.'’_-]/.test(text[end - 1])) end--;   // "Vance." -> "Vance"
  if (end <= start) return null;
  const range = document.createRange();
  range.setStart(at.node, start);
  range.setEnd(at.node, end);
  const rect = range.getBoundingClientRect();
  return rect.left <= x + 2 && x - 2 <= rect.right && rect.top <= y + 2 && y - 2 <= rect.bottom ? range : null;
}

function selectionInUnit(): Pending | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  const where = (node: Node, offset: number) => {
    const el = (node.nodeType === Node.TEXT_NODE ? node.parentElement : (node as Element))?.closest("[data-start]");
    const unit = el?.closest("[data-unit]");
    if (!el || !unit) return null;
    const base = Number(el.getAttribute("data-start"));
    const inside = node.nodeType === Node.TEXT_NODE ? utf16ToCodePoints(node.textContent ?? "", offset) : 0;
    return { unit: unit.getAttribute("data-unit") ?? "", text: unit.getAttribute("data-text") ?? "", at: base + inside };
  };
  const a = where(range.startContainer, range.startOffset);
  const b = where(range.endContainer, range.endOffset);
  if (!a || !b || a.unit !== b.unit) return null;
  const [start, end] = trimSelection(a.text, Math.min(a.at, b.at), Math.max(a.at, b.at));
  if (end <= start) return null;
  const rect = range.getBoundingClientRect();
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - 340));
  const top = rect.bottom + 270 < window.innerHeight ? rect.bottom + 8 : Math.max(12, rect.top - 270);
  return { unitId: a.unit, start, end, text: sliceCodePoints(a.text, start, end), at: { left, top } };
}

/** Shown in place of a part the checks could not finish on: nothing of it is shared (fail closed). */
export const UNCHECKED = "This part couldn't be checked, so it is hidden.";

/** A part with text whose shared version is empty: the engine withheld it after a checking error. */
export function unchecked(u: { original: string; redacted: string; hidden?: boolean }): boolean {
  return u.original.trim() !== "" && u.redacted === "";
}

export function Review({ jobId, fileName, session, preferredFormat, clipboardWarning = true, onSession, onJob, onClose }: Props) {
  const [job, setJob] = useState<Job | null>(null);
  const [units, setUnits] = useState<UnitView[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [addCategory, setAddCategory] = useState("PATIENT");
  const [everywhere, setEverywhere] = useState(true);
  const [hover, setHover] = useState<DOMRect | null>(null);
  const [pages, setPages] = useState<PageInfo[]>([]);
  const [pageBoxes, setPageBoxes] = useState<PageBox[]>([]);
  const [areas, setAreas] = useState<CoveredArea[]>([]);
  const [layout, setLayout] = useState<"text" | "pages">("text");
  const [revision, setRevision] = useState(0);
  const [canReadPictures, setCanReadPictures] = useState(true);
  const [attest, setAttest] = useState(false);
  const [format, setFormat] = useState("");
  const picked = useRef(false);            // the physician chose a format: keep it when the file reloads
  useEffect(() => {
    if (!canReadPictures && PAGE_FORMATS.includes(format)) {
      const first = formatsOf(job).find((f) => !PAGE_FORMATS.includes(f));
      if (first) setFormat(first);
    }
  }, [canReadPictures, format, job]);
  const [header, setHeader] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const reviewingRef = useRef(false);

  const apply = useCallback((j: Job) => {
    setJob(j);
    onJob(j);
  }, [onJob]);

  const load = useCallback(async () => {
    const [j, v] = await Promise.all([api.job(jobId), api.view(jobId)]);
    apply(j);
    setUnits(v.units);
    setPages(v.pages ?? []);
    setPageBoxes(v.page_boxes ?? []);
    setAreas(v.areas ?? []);
    setRevision((r) => r + 1);
    // The file's own type first (D-33), unless Settings names another format this file can have (D-35).
    const first = preferredFormat && preferredFormat !== "same" && formatsOf(j).includes(preferredFormat)
      ? preferredFormat : formatsOf(j)[0];
    setFormat((f) => (picked.current && formatsOf(j).includes(f) ? f : first));
    return v.units;
  }, [jobId, apply, preferredFormat]);

  useEffect(() => {
    load().catch((e: unknown) => setError(e instanceof ApiError ? e.message : String(e)));
    api.health().then((h) => setCanReadPictures(h.text_recognition !== false)).catch(() => undefined);
    // patient data stays in memory only while this screen is open
    return () => { setUnits([]); setPages([]); setPageBoxes([]); setAreas([]); };
  }, [load]);

  const items: Item[] = useMemo(() => units.flatMap((u) => u.highlights_original.map((h) => {
    const r = u.highlights_redacted.find((x) => x.finding_id === h.finding_id);
    return {
      ...h, unit_id: u.unit_id, original: sliceCodePoints(u.original, h.start, h.end),
      replacement: r ? sliceCodePoints(u.redacted, r.start, r.end) : "",
    };
  })), [units]);
  const toCheck = items.filter((i) => i.status === "review");
  const current = items.find((i) => i.finding_id === selected) ?? null;
  const counts = useMemo(() => {
    const c = new Map<Family, number>();
    for (const i of items) if (i.status !== "review" && i.status !== "kept_by_user") c.set(family(i.category), (c.get(family(i.category)) ?? 0) + 1);
    return [...c.entries()];
  }, [items]);
  const byId = useMemo(() => new Map(items.map((i) => [i.finding_id, i as Highlight])), [items]);
  const visibleRows = useMemo(() => groupUnits(units.filter((u) => !u.hidden)), [units]);
  const hiddenRows = useMemo(() => groupUnits(units.filter((u) => u.hidden)), [units]);
  const hiddenCount = units.filter((u) => u.hidden).length;

  const pick = (id: string) => {
    setSelected(id);
    setPending(null);
    requestAnimationFrame(() => {
      scroller.current?.querySelector(`[data-finding="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
    });
  };

  const runAs = (label: string, work: () => Promise<void>) => {
    setWorking(label);
    return run(work);
  };
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      if (e instanceof ApiError && e.status === 409) await load().catch(() => undefined);
    } finally {
      setBusy(false);
      setWorking(null);
    }
  };

  const decide = (action: "remove" | "keep") => current && runAs("Updating the version to share…", async () => {
    const id = current.finding_id;
    const wasReview = current.status === "review";
    const word = current.original;
    apply(await api.decide(jobId, id, action));
    await load();
    setNotice(action === "remove" ? `“${word}” stays hidden in the version to share.`
      : `“${word}” is now shown as written in the version to share.`);
    // A review item is settled (D-25): the next one is shown. Any other word stays picked, so the
    // change can be seen and changed back.
    const next = wasReview ? toCheck.find((i) => i.finding_id !== id) : undefined;
    pick(next ? next.finding_id : id);
  });

  const addMissed = () => pending && runAs("Replacing it in the version to share…", async () => {
    apply(await api.add(jobId, pending.unitId, pending.start, pending.end, addCategory, everywhere));
    setPending(null);
    window.getSelection()?.removeAllRanges();
    await load();
  });

  const takeBack = () => current && runAs("Updating the version to share…", async () => {
    apply(await api.decide(jobId, current.finding_id, "undo"));
    setSelected(null);
    await load();
  });

  const cover = (page: number, box: Box) => runAs("Covering that area…", async () => {
    apply(await api.cover(jobId, page, box));
    await load();
  });

  const uncover = (areaId: string) => runAs("Uncovering that area…", async () => {
    apply(await api.uncover(jobId, areaId));
    await load();
  });

  /** Hovering the original shows which word a click would mark; a click marks that word. */
  const trackHover = (e: MouseEvent) => {
    if (!reviewingRef.current || e.buttons) return;
    const range = wordAt(e.clientX, e.clientY);
    setHover(range ? range.getBoundingClientRect() : null);
  };
  const markClicked = (e: MouseEvent) => {
    if (!reviewingRef.current) return;
    const sel = window.getSelection();
    if (sel && sel.isCollapsed) {
      const range = wordAt(e.clientX, e.clientY);
      if (range) {
        sel.removeAllRanges();
        sel.addRange(range);
      }
    }
    const p = selectionInUnit();
    if (p) {
      setPending(p);
      setSelected(null);
      setHover(null);
    }
  };

  const approve = () => runAs("Approving…", async () => {
    apply(await api.approve(jobId));
  });

  const download = () => runAs("Preparing the file to share and checking it once more…", async () => {
    const { name, blob } = await api.export(jobId, format, header && TEXT_ONLY.includes(format));
    const saved = await saveFile(name, blob);
    setNotice(saved ? `Saved as ${name}. Upload this file to your AI service.` : NOT_SAVED);
    apply(await api.job(jobId));
  });

  const showReport = () => runAs("Preparing the report…", async () => {
    setReport(await api.report(jobId));
  });

  const reportPdf = () => runAs("Preparing the report PDF…", async () => {
    const { name, blob } = await api.reportPdf(jobId);
    const saved = await saveFile(name, blob);
    setNotice(saved ? `Report saved as ${name}. It contains no patient details.` : NOT_SAVED);
  });

  const copy = () => runAs("Checking the text once more before copying…", async () => {
    const { blob } = await api.export(jobId, format === "csv" ? "csv" : "txt");   // pictures are copied as text
    if (!(await copyText(await blob.text()))) throw new ApiError("Copying is not available here. Use Download instead.", "copy_failed", 0);
    setNotice(session.clipboardNoteSeen || !clipboardWarning ? "Copied." :
      "Copied. Your computer may keep a clipboard history or sync it to other devices; clear it when you are done.");
    onSession({ clipboardNoteSeen: true });
    apply(await api.job(jobId));
  });

  const discard = () => runAs("Discarding the file…", async () => {
    await api.discard(jobId);
    onClose(true);
  });

  reviewingRef.current = job?.state === "NEEDS_REVIEW";
  if (!job) {
    return (
      <div className="page">
        {error ? <p className="muted">{error}</p> : <p className="loading" role="status"><Spinner />Opening the file…</p>}
      </div>
    );
  }
  const gate = job.state === "BLOCKED" ? GATE.BLOCK : GATE[job.gate];
  const reviewing = job.state === "NEEDS_REVIEW";
  const approved = job.state === "APPROVED" || job.state === "EXPORTED";
  const reasons = Object.entries(job.gate_reasons ?? {});
  // QA-013: after a stopped download with nothing left to decide, reading the file again and
  // confirming once more is what lets the reviewer go on (the next download is checked again).
  const canApprove = job.gate === "PASS" || (job.gate === "REVIEW" && reasons.length === 1 && reasons[0][0] === "export_rescan");

  const row = (r: { key: string; label: string; units: UnitView[] }) => (
    <div className="row" key={r.key}>
      <div className="cell orig">
        {r.label && <div className="marker">{r.label}</div>}
        {r.units.map((u) => (
          <span key={u.unit_id} className={r.units.length > 1 ? "csvcell" : "block"} data-unit={u.unit_id} data-text={u.original}>
            <Marked text={u.original} highlights={u.highlights_original} selected={selected} onPick={pick} />
          </span>
        ))}
      </div>
      <div className="cell red">
        {r.label && <div className="marker">{r.label}</div>}
        {r.units.map((u) => (
          <span key={u.unit_id} className={r.units.length > 1 ? "csvcell" : "block"}>
            {unchecked(u)
              ? <span className="unchecked" role="note">{UNCHECKED}</span>
              : <Marked text={u.redacted} highlights={u.highlights_redacted} selected={selected} onPick={pick} />}
          </span>
        ))}
      </div>
    </div>
  );

  return (
    <div className="review">
      <header className="topbar">
        <button className="link" onClick={() => onClose(false)}>← All files</button>
        <div className="title">
          <strong title="Shown only on this computer">{fileName}</strong>
          <span className="chip">{job.source_type.toUpperCase()}</span>
        </div>
        <ol className="stepper" aria-label="Progress">
          {STEPS.map((name, i) => {
            const at = job.state === "BLOCKED" ? 0 : job.state === "EXPORTED" ? 3 : approved ? 2 : job.gate === "PASS" ? 1 : 0;
            const tone = job.state === "BLOCKED" && i === 0 ? "stopped" : i < at ? "done" : i === at ? "now" : "";
            return <li key={name} className={tone} aria-current={i === at ? "step" : undefined}><span className="n">{tone === "done" ? "✓" : i + 1}</span>{name}</li>;
          })}
        </ol>
        <span className={`badge ${gate.tone}`}>{approved ? (job.state === "EXPORTED" ? "Downloaded" : "Approved") : gate.label}</span>
      </header>

      {job.state === "BLOCKED" && (
        <div className="banner stop" role="alert">
          <strong>This file can't be shared yet.</strong>
          <ul>
            {reasons.map(([k, n]) => <li key={k}>{reasonWording(k, n)}</li>)}
            {job.unsupported.map((u, i) => <li key={`u${i}`}>{u}</li>)}
          </ul>
          <p>Please remove those parts from the file, save it again and add it here.</p>
        </div>
      )}
      {job.warnings.length > 0 && (
        <div className="banner warn"><ul>{job.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></div>
      )}

      <div className="workspace">
        {report ? (
          <section className="panes report-pane" aria-label="Report">
            <div className="row head single">
              <div className="cell">Report <span className="muted">(no patient details)</span></div>
              <div className="cell right"><button className="link" onClick={() => setReport(null)}>Back to the file</button></div>
            </div>
            <div className="scroll"><ReportView report={report} /></div>
          </section>
        ) : (
        <section className="panes" aria-label="Original and shared version side by side">
          <div className="row head">
            <div className="cell head-orig">
              Original <span className="muted">stays on this computer</span>
              {pages.length > 0 && (
                <span className="layout" role="group" aria-label="Show">
                  <button className={layout === "text" ? "on" : ""} aria-pressed={layout === "text"} onClick={() => setLayout("text")}>Text</button>
                  <button className={layout === "pages" ? "on" : ""} aria-pressed={layout === "pages"} onClick={() => setLayout("pages")}>Pages</button>
                </span>
              )}
            </div>
            <div className="cell head-red">Version to share</div>
          </div>
          {layout === "pages" && pages.length > 0 ? (
            <div className="scroll" ref={scroller}>
              {reviewing && (
                <p className="muted small page-hint">
                  To replace a word, use the Text view. Here, drag over anything on the right that must not be shared, such as a signature, a photo or
                  handwriting, to cover it. Click a covered area to uncover it.
                </p>
              )}
              <PageView jobId={jobId} pages={pages} boxes={pageBoxes} areas={areas} items={byId} selected={selected}
                reviewing={reviewing && !busy} revision={revision} onPick={pick} onCover={cover} onUncover={uncover} />
            </div>
          ) : (
          <div
            className={`scroll${reviewing ? " can-mark" : ""}`}
            ref={scroller}
            onMouseMove={trackHover}
            onMouseLeave={() => setHover(null)}
            onScroll={() => setHover(null)}
            onMouseUp={markClicked}
          >
            {hover && reviewing && !pending && (
              <div className="hover-word" aria-hidden="true"
                style={{ left: hover.left - 2, top: hover.top - 1, width: hover.width + 4, height: hover.height + 2 }} />
            )}
            {reviewing ? (
              <p className="muted small page-hint mark-hint">
                Missed something? Click a word, or drag over any text, in the Original column to replace it.
              </p>
            ) : job.state === "BLOCKED" ? (
              <p className="muted small page-hint mark-hint">Marking is off while this file can't be shared.</p>
            ) : null}
            {visibleRows.map(row)}
            {hiddenCount > 0 && (
              <div className="hidden-section">
                <button className="link" onClick={() => setShowHidden(!showHidden)}>
                  {showHidden ? "Hide" : "Show"} hidden content ({hiddenCount}): comments, tracked changes, document and picture
                  details. Not included in the download.
                </button>
                {showHidden && hiddenRows.map(row)}
              </div>
            )}
          </div>
          )}
        </section>
        )}

        {busy && working && <div className="toast"><Working>{working}</Working></div>}
        <aside className="side">
          {error && <div className="banner stop" role="alert">{error}</div>}
          {notice && <div className="banner ok" role="status">{notice}</div>}

          <div className="card">
            <h3>Summary</h3>
            <div className="tally">
              <div><CountUp value={counts.reduce((n, [, c]) => n + c, 0)} /><span>replaced</span></div>
              <div className={toCheck.length ? "check" : ""}><CountUp value={toCheck.length} /><span>to check</span></div>
            </div>
            {counts.length === 0 ? <p className="muted">Nothing identifying was found.</p> : (
              <ul className="counts">
                {counts.map(([f, n]) => <li key={f}><span className={`dot f-${f}`} />{FAMILY_LABEL[f]}: {n} replaced</li>)}
              </ul>
            )}
          </div>

          {pending && reviewing && (
            <div className="card floating" role="dialog" aria-label="Mark missed information"
              style={{ left: pending.at.left, top: pending.at.top }}
              onKeyDown={(e) => { if (e.key === "Escape") setPending(null); }}>
              <h3>Mark missed information</h3>
              <p className="quote">“{pending.text}”</p>
              <label>
                Type
                <select value={addCategory} autoFocus onChange={(e) => setAddCategory(e.target.value)}>
                  {ADDABLE.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
                </select>
              </label>
              <label className="check small">
                <input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} />
                Also replace it everywhere else in this file
              </label>
              <div className="actions">
                <button className="primary" disabled={busy} onClick={addMissed}>Replace it</button>
                <button disabled={busy} onClick={() => setPending(null)}>Cancel</button>
              </div>
            </div>
          )}

          {current && (
            <div className="card">
              <h3><span className={`dot f-${family(current.category)}`} />{categoryLabel(current.category)}</h3>
              <p className="muted">{STATUS_WORDING[current.status]}</p>
              {current.status === "review" && <p>{reviewWording(current)}</p>}
              <dl>
                <dt>Original</dt><dd className="quote">“{current.original}”</dd>
                <dt>Shared as</dt><dd className="quote">{current.status === "review" ? "(hidden until you decide)"
                  : current.status === "kept_by_user" ? "(shown as written)" : current.replacement}</dd>
              </dl>
              {reviewing && ["auto", "review", "removed_by_user", "kept_by_user"].includes(current.status) && (() => {
                const hidden = current.status === "auto" || current.status === "removed_by_user";
                const shown = current.status === "kept_by_user";
                return (
                  <div className="actions choice" role="group" aria-label="In the version to share">
                    <button className={hidden ? "chosen" : current.status === "review" ? "primary" : ""} aria-pressed={hidden}
                      disabled={busy || hidden} onClick={() => decide("remove")}>{hidden && "✓ "}{HIDE}</button>
                    <button className={shown ? "chosen" : ""} aria-pressed={shown}
                      disabled={busy || shown} onClick={() => decide("keep")}>{shown && "✓ "}{SHOW}</button>
                  </div>
                );
              })()}
              {reviewing && current.status === "auto" && (
                <p className="muted small">Not identifying, such as a common word? Choose {SHOW}.</p>
              )}
              {reviewing && current.status === "added_by_user" && (
                <div className="actions">
                  <button disabled={busy} onClick={takeBack}>Take back</button>
                </div>
              )}
            </div>
          )}

          {toCheck.length > 0 && (reviewing || job.state === "BLOCKED") && (
            <div className="card">
              <h3>Needs your check</h3>
              {!reviewing && <p className="muted">You can look at these now. You decide on them once the file can be checked in full.</p>}
              <ol className="checklist">
                {toCheck.map((i) => (
                  <li key={i.finding_id}>
                    <button className={`item${selected === i.finding_id ? " sel" : ""}`} onClick={() => pick(i.finding_id)}>
                      <span className="dot f-review" />“{i.original}” <span className="muted">{categoryLabel(i.category)}</span>
                    </button>
                  </li>
                ))}
              </ol>
            </div>
          )}

          {reviewing && (
            <div className="card">
              <h3>Approve</h3>
              {job.gate !== "PASS" ? (
                <ul className="muted">{reasons.map(([k, n]) => <li key={k}>{reasonWording(k, n)}</li>)}</ul>
              ) : (
                <p className="muted">
                  Read the version to share. Click a word or select any text the check missed to replace it
                  {pages.length > 0 ? "; in Pages, drag over anything else that must not be shared." : "."}
                </p>
              )}
              <label className="check">
                <input type="checkbox" checked={attest} onChange={(e) => setAttest(e.target.checked)} disabled={!canApprove} />
                {ATTESTATION}
              </label>
              <button className="primary wide" disabled={busy || !canApprove || !attest} onClick={approve}>Approve</button>
            </div>
          )}

          {approved && (
            <div className="card">
              <h3>Share with your AI service</h3>
              {!session.reminded.includes(jobId) ? (
                <>
                  <p>{AI_REMINDER}</p>
                  <button className="primary wide" onClick={() => onSession({ reminded: [...session.reminded, jobId] })}>I understand</button>
                </>
              ) : (
                <>
                  <label>
                    Format
                    <select value={format} onChange={(e) => { picked.current = true; setFormat(e.target.value); }}>
                      {formatsOf(job).map((v) => (
                        <option key={v} value={v} disabled={PAGE_FORMATS.includes(v) && !canReadPictures}>
                          {FORMAT_NAMES[v] ?? v}
                        </option>
                      ))}
                    </select>
                  </label>
                  {format === formatsOf(job)[0] && <p className="muted small">The same type as your file.</p>}
                  {format === "pdf" && (
                    <p className="muted small">
                      The same pages and layout, with the shared wording as real text you can select. Each replaced
                      item shows its code on a grey band, the areas you covered are painted over, and in pictures only
                      the words that were read stay visible.
                    </p>
                  )}
                  {PICTURE_FORMATS.includes(format) && (
                    <p className="muted small">
                      Built from pictures of the pages: replaced items and the areas you covered are painted over,
                      and in pictures only the words that were read stay visible.
                    </p>
                  )}
                  {PICTURE_FORMATS.includes(format) && (job.page_codes_short ?? 0) > 0 && (
                    <p className="banner warn small" role="status">
                      {job.page_codes_short === 1 ? "1 replaced item is" : `${job.page_codes_short} replaced items are`} shown
                      by type only in this download, for example [PATIENT], because the whole code does not fit in
                      {job.page_codes_short === 1 ? " its" : " their"} place on the page at a size that can be read. Names
                      can't be restored later for {job.page_codes_short === 1 ? "that item" : "those items"}.
                      {formatsOf(job).some((v) => !PICTURE_FORMATS.includes(v)) &&
                        ` The ${formatsOf(job).includes("pdf") ? "PDF, text and Markdown downloads" : "text and Markdown downloads"} keep every code.`}
                    </p>
                  )}
                  {TEXT_ONLY.includes(format) && (
                    <label className="check small">
                      <input type="checkbox" checked={header} onChange={(e) => setHeader(e.target.checked)} />
                      Add a first line: "Safe Harbor candidate", the date and the engine version
                    </label>
                  )}
                  <div className="actions">
                    <button className="primary" disabled={busy} onClick={download}>Download for AI</button>
                    <button disabled={busy} onClick={copy}>Copy</button>
                  </div>
                  <p className="muted small">The file is checked again as it is written. Its name never contains the patient's name.</p>
                </>
              )}
            </div>
          )}

          <div className="card">
            <h3>Report</h3>
            <p className="muted small">What was found and replaced, the accuracy evidence and the 18 Safe Harbor checks.</p>
            <div className="actions">
              <button disabled={busy} onClick={report ? () => setReport(null) : showReport}>{report ? "Hide report" : "Show report"}</button>
              <button disabled={busy} onClick={reportPdf}>Download report (PDF)</button>
            </div>
          </div>

          <button className="link danger" disabled={busy} onClick={discard}>Discard this file</button>
        </aside>
      </div>
    </div>
  );
}
