import {
  useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent as KeyEvent,
  type MouseEvent, type Ref,
} from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { copyText } from "../clipboard.ts";
import { CountUp } from "../components/CountUp.tsx";
import { DocBlocks, SheetGrid, UnitText } from "../components/DocPanes.tsx";
import { PageView, type PageTool, type Show } from "../components/PageView.tsx";
import { ReportView } from "../components/ReportView.tsx";
import { Spinner, Working } from "../components/Spinner.tsx";
import { focusWhenDrawn, useDelayed, useFocusReturn } from "../hooks.ts";
import { scrollMemory, slippedClick, type Point } from "../interaction.ts";
import {
  ADDABLE, AI_REMINDER, ATTESTATION, categoryLabel, family, FAMILY_LABEL, GATE, locatorLabel, reasonWording, reviewWording, STATUS_WORDING, type Family, HIDE, SHOW,
} from "../labels.ts";
import { sliceCodePoints, trimSelection, utf16ToCodePoints } from "../text.ts";
import type { Box, CoveredArea, Highlight, Job, PageBox, PageInfo, Report, TableRisk, UnitView } from "../types.ts";

export { UNCHECKED, unchecked } from "../components/DocPanes.tsx";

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

/** Text selected in the original (to mark it) or in the version to share (to change its wording). */
interface Pending {
  kind: "mark" | "edit";
  unitId: string;
  start: number;          // code points of the original text
  end: number;
  text: string;           // the original text selected (mark), or the shared text selected (edit)
  replaces?: string;      // edit: the original text the new wording takes the place of
  at: { left: number; top: number };
}

/** A box drawn on a page to mark text the check missed (contract 0.8.0). */
interface PendingBox {
  page: number;
  box: Box;
  at: { left: number; top: number };
}

/** One step the reviewer took, with how to take it back and do it again (D-46). */
interface Step {
  label: string;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
}

// Names of the download formats; the engine says which ones a file has, its own type first (D-33).
const FORMAT_NAMES: Record<string, string> = {
  md: "Markdown (.md)",
  txt: "Plain text (.txt)",
  csv: "Spreadsheet (.csv)",
  xlsx: "Excel workbook (.xlsx)",
  docx: "Word document (.docx)",
  json: "Same structure as your file (.json)",
  pdf: "PDF, the same pages and layout (.pdf)",
  png: "Picture (.png)",
  jpg: "Picture (.jpg)",
  tiff: "Picture (.tiff)",
};
const formatsOf = (j: Job | null): string[] => j?.export_formats?.length ? j.export_formats : ["md"];
const PAGE_FORMATS = ["pdf", "png", "jpg", "tiff"];
const PICTURE_FORMATS = ["png", "jpg", "tiff"];      // pictures only; a PDF download is real text on the page's look (D-45)
const TEXT_ONLY = ["md", "txt"];          // formats that take the optional first line
const WORD = /[\p{L}\p{N}@._'’-]/u;       // characters a hovered or clicked word is made of
const STEPS = ["Check", "Approve", "Share"];
const RETYPABLE = ["auto", "review", "removed_by_user", "kept_by_user", "added_by_user"];
const MAX_STEPS = 50;

/** Where the focus goes after a decision: the safe choice for the item now picked, never Show it as
 * written, or the item's card when the safe choice is already made. */
const AFTER_DECISION = () => document.querySelector("[data-focus='hide']:not(:disabled)") ?? document.querySelector("[data-focus='item']");
/** The picked item's card. After its type is changed the focus goes here, not back to the type list:
 * a list in focus would take the next J, K, H or S as a type to jump to. */
const ITEM_CARD = () => document.querySelector("[data-focus='item']");
/** Where the focus goes once the file is approved: the first control of the sharing step. */
const SHARE_STEP = () => document.querySelector("[data-focus='share']");

/** A held Enter key repeats: on the two choices for a word it must not decide one item after another. */
const noRepeat = (e: KeyEvent) => {
  if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault();
};

interface HoverHandle {
  show: (rect: DOMRect | null) => void;
}

const sameRect = (a: DOMRect | null, b: DOMRect | null) =>
  a === b || (a !== null && b !== null && a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height);

/** The outline under the word a click would mark. It keeps its own state, so following the pointer
 * draws this outline only, never the document, and only when the pointer reaches another word. It
 * stays on the page, on a layer of its own, and is moved with a transform and hidden, never taken
 * out: taking it out and putting it back made the browser paint a large file again each time (a
 * 1,500-row spreadsheet: up to 100 ms for each word the pointer crossed). */
function HoverWord({ ref, hidden }: { ref: Ref<HoverHandle>; hidden: boolean }) {
  const [rect, setRect] = useState<DOMRect | null>(null);
  useImperativeHandle(ref, () => ({ show: (next) => setRect((now) => (sameRect(now, next) ? now : next)) }), []);
  const shown = rect !== null && !hidden;
  return (
    <div className={`hover-word${shown ? "" : " off"}`} aria-hidden="true"
      style={rect ? { transform: `translate(${rect.left - 2}px, ${rect.top - 1}px)`, width: rect.width + 4, height: rect.height + 2 } : undefined} />
  );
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

/** The selection, if it lies within one unit of one side: (unit, code-point range, where to open). */
function selectionIn(attr: "data-unit" | "data-shared") {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  const where = (node: Node, offset: number) => {
    const el = (node.nodeType === Node.TEXT_NODE ? node.parentElement : (node as Element))?.closest("[data-start]");
    const unit = el?.closest(`[${attr}]`);
    if (!el || !unit) return null;
    const base = Number(el.getAttribute("data-start"));
    const inside = node.nodeType === Node.TEXT_NODE ? utf16ToCodePoints(node.textContent ?? "", offset) : 0;
    return { unit: unit.getAttribute(attr) ?? "", text: unit.getAttribute("data-text") ?? "", at: base + inside };
  };
  const a = where(range.startContainer, range.startOffset);
  const b = where(range.endContainer, range.endOffset);
  if (!a || !b || a.unit !== b.unit) return null;
  const [start, end] = trimSelection(a.text, Math.min(a.at, b.at), Math.max(a.at, b.at));
  if (end <= start) return null;
  const rect = range.getBoundingClientRect();
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - 380));
  const top = rect.bottom + 300 < window.innerHeight ? rect.bottom + 8 : Math.max(12, rect.top - 300);
  return { unitId: a.unit, start, end, text: sliceCodePoints(a.text, start, end), at: { left, top } };
}

/** Code points of the shared text start..end as code points of the original text: plain text
 * between items is the same on both sides; an item cut by the selection is taken whole. */
export function sharedToOriginal(u: UnitView, start: number, end: number): [number, number] {
  const pairs = u.highlights_redacted
    .map((r) => ({ r, o: u.highlights_original.find((h) => h.finding_id === r.finding_id) }))
    .filter((p): p is { r: Highlight; o: Highlight } => p.o !== undefined)
    .sort((a, b) => a.r.start - b.r.start);
  const map = (pos: number, isEnd: boolean): number => {
    let shift = 0;
    for (const { r, o } of pairs) {
      if (pos < r.start || (isEnd && pos === r.start)) break;
      if (pos < r.end || (isEnd && pos === r.end)) return isEnd ? o.end : o.start;
      shift = o.end - r.end;
    }
    return pos + shift;
  };
  return [map(start, false), map(end, true)];
}

export function Review({ jobId, fileName, session, preferredFormat, clipboardWarning = true, onSession, onJob, onClose }: Props) {
  const [job, setJob] = useState<Job | null>(null);
  const [units, setUnits] = useState<UnitView[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [pendingBox, setPendingBox] = useState<PendingBox | null>(null);
  const [addCategory, setAddCategory] = useState("PATIENT");
  const [everywhere, setEverywhere] = useState(true);
  const [wording, setWording] = useState("");
  const hover = useRef<HoverHandle>(null);
  const pressAt = useRef<Point | null>(null);   // where the button went down in the document
  const [pages, setPages] = useState<PageInfo[]>([]);
  const [pageBoxes, setPageBoxes] = useState<PageBox[]>([]);
  const [areas, setAreas] = useState<CoveredArea[]>([]);
  const [layout, setLayout] = useState<"text" | "pages" | null>(null);
  const [show, setShow] = useState<Show>("both");
  const [tool, setTool] = useState<PageTool>("select");
  const [revision, setRevision] = useState(0);
  const [canReadPictures, setCanReadPictures] = useState(true);
  const [attest, setAttest] = useState(false);
  const [format, setFormat] = useState("");
  const [past, setPast] = useState<Step[]>([]);
  const [future, setFuture] = useState<Step[]>([]);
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
  const [popError, setPopError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const [stopped, setStopped] = useState<string | null>(null);
  const [risk, setRisk] = useState<TableRisk | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const reviewingRef = useRef(false);
  const inFlight = useRef(false);           // one piece of work at a time, however fast the clicks
  const focusAfter = useFocusReturn(busy);
  const showWorking = useDelayed(busy && working !== null);

  const apply = useCallback((j: Job) => {
    setJob(j);
    onJob(j);
  }, [onJob]);

  const load = useCallback(async (): Promise<{ units: UnitView[]; areas: CoveredArea[] } | null> => {
    const j = await api.job(jobId);
    apply(j);
    if (j.state === "PROCESSING") return null;
    const v = await api.view(jobId);
    setUnits(v.units);
    setPages(v.pages ?? []);
    setPageBoxes(v.page_boxes ?? []);
    setAreas(v.areas ?? []);
    setRevision((r) => r + 1);
    setLayout((l) => l ?? ((v.pages ?? []).length > 0 ? "pages" : "text"));
    if (j.source_type === "csv" || j.source_type === "xlsx") api.risk(jobId).then(setRisk).catch(() => setRisk(null));
    // The file's own type first (D-33), unless Settings names another format this file can have (D-35).
    const first = preferredFormat && preferredFormat !== "same" && formatsOf(j).includes(preferredFormat)
      ? preferredFormat : formatsOf(j)[0];
    setFormat((f) => (picked.current && formatsOf(j).includes(f) ? f : first));
    return { units: v.units, areas: v.areas ?? [] };
  }, [jobId, apply, preferredFormat]);

  useEffect(() => {
    load().catch((e: unknown) => setError(e instanceof ApiError ? e.message : String(e)));
    api.health().then((h) => setCanReadPictures(h.text_recognition !== false)).catch(() => undefined);
    // patient data stays in memory only while this screen is open
    return () => { setUnits([]); setPages([]); setPageBoxes([]); setAreas([]); };
  }, [load]);

  // A file still being checked (contract 0.8.0): follow its progress, then open it.
  const processing = job?.state === "PROCESSING";
  useEffect(() => {
    if (!processing) return undefined;
    let live = true;
    const timer = window.setInterval(() => {
      load().catch((e: unknown) => {
        if (!live) return;
        window.clearInterval(timer);
        setStopped(e instanceof ApiError ? e.message : "This file could not be checked.");
      });
    }, 450);
    return () => { live = false; window.clearInterval(timer); };
  }, [processing, load]);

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
    for (const i of items) {
      if (i.status !== "review" && i.status !== "kept_by_user" && i.category !== "WORDING") c.set(family(i.category), (c.get(family(i.category)) ?? 0) + 1);
    }
    return [...c.entries()];
  }, [items]);
  const edits = items.filter((i) => i.category === "WORDING").length;
  const byId = useMemo(() => new Map(items.map((i) => [i.finding_id, i as Highlight])), [items]);
  const visible = useMemo(() => units.filter((u) => !u.hidden), [units]);
  const hiddenUnits = useMemo(() => units.filter((u) => u.hidden), [units]);
  const isSheet = job?.source_type === "csv" || job?.source_type === "xlsx";
  const itemsRef = useRef<Item[]>([]);
  itemsRef.current = items;
  const areasRef = useRef<CoveredArea[]>([]);
  areasRef.current = areas;

  // The same function for every render, so the document and grid (memoised) are not drawn again for it.
  const pick = useCallback((id: string) => {
    setSelected(id);
    setPending(null);
    setPendingBox(null);
    requestAnimationFrame(() => {
      scroller.current?.querySelector(`[data-finding="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
    });
  }, []);

  // Where the reader was in this file, in each layout: the document opens there again after the report,
  // after the other layout, or after another file. Numbers only, in memory; Lock clears them.
  const restoredFor = useRef<string | null>(null);
  const placeKey = `${jobId}:${layout ?? "text"}`;
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) {
      restoredFor.current = null;
      return;
    }
    if (restoredFor.current === placeKey || units.length === 0) return;
    restoredFor.current = placeKey;
    const top = scrollMemory.get(placeKey);
    if (top) el.scrollTop = top;
  });
  const keepPlace = () => {
    if (scroller.current && restoredFor.current === placeKey) scrollMemory.set(placeKey, scroller.current.scrollTop);
  };

  /** Work on the engine, one piece at a time: a second click, a key pressed twice or a shortcut while
   * work runs does nothing. Afterwards the keyboard focus goes back to the control used, or to `then`. */
  const runAs = (label: string, work: () => Promise<void>, then?: () => Element | null, options?: { nearby?: boolean }) => {
    if (inFlight.current) return Promise.resolve();
    focusAfter(then, options);
    setWorking(label);
    return run(work);
  };
  const run = async (work: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await work();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      if (e instanceof ApiError && e.status === 409) await load().catch(() => undefined);
    } finally {
      inFlight.current = false;
      setBusy(false);
      setWorking(null);
    }
  };

  /** Remember a step so it can be taken back (Ctrl+Z) and done again (Ctrl+Shift+Z). */
  const record = (step: Step) => {
    setPast((p) => [...p.slice(-(MAX_STEPS - 1)), step]);
    setFuture([]);
  };
  const newIds = (before: Set<string>, after: UnitView[] | undefined, keep: (h: Highlight) => boolean) =>
    (after ?? []).flatMap((u) => u.highlights_original)
      .filter((h) => !before.has(h.finding_id) && keep(h)).map((h) => h.finding_id);
  const addedByYou = (h: Highlight) => h.status === "added_by_user" && h.category !== "WORDING";
  const ids = () => new Set(itemsRef.current.map((i) => i.finding_id));

  const undo = () => {
    const step = past[past.length - 1];
    if (!step || busy) return;
    void runAs(`Taking back: ${step.label}…`, async () => {
      await step.undo();
      setPast((p) => p.slice(0, -1));
      setFuture((f) => [...f, step]);
      setNotice(`Taken back: ${step.label}.`);
    }, undefined, { nearby: false });
  };
  const redo = () => {
    const step = future[future.length - 1];
    if (!step || busy) return;
    void runAs(`Doing again: ${step.label}…`, async () => {
      await step.redo();
      setFuture((f) => f.slice(0, -1));
      setPast((p) => [...p, step]);
      setNotice(`Done again: ${step.label}.`);
    }, undefined, { nearby: false });
  };

  const decideItem = async (id: string, action: "remove" | "keep" | "undo" | "reopen") => {
    apply(await api.decide(jobId, id, action));
    await load();
  };
  /** The decision that gives an item back the state it had (D-46). */
  const restoreState = (id: string, status: string) =>
    decideItem(id, status === "removed_by_user" ? "remove" : status === "kept_by_user" ? "keep" : "reopen");

  const decide = (action: "remove" | "keep") => current && runAs("Updating the version to share…", async () => {
    const id = current.finding_id;
    const before = current.status;
    const wasReview = before === "review";
    const word = current.original;
    await decideItem(id, action);
    record({ label: action === "remove" ? `“${word}” hidden` : `“${word}” shown as written`,
      undo: () => restoreState(id, before), redo: () => decideItem(id, action) });
    setNotice(action === "remove" ? `“${word}” stays hidden in the version to share.`
      : `“${word}” is now shown as written in the version to share.`);
    // A review item is settled (D-25): the next one is shown. Any other word stays picked, so the
    // change can be seen and changed back.
    const next = wasReview ? toCheck.find((i) => i.finding_id !== id) : undefined;
    pick(next ? next.finding_id : id);
  }, AFTER_DECISION);

  const retype = (category: string) => current && category !== current.category && runAs("Changing its type…", async () => {
    const id = current.finding_id;
    const { status, category: before } = current;
    const doIt = async () => {
      apply(await api.retype(jobId, id, category));
      await load();
    };
    await doIt();
    record({ label: `type changed to ${categoryLabel(category).toLowerCase()}`, redo: doIt,
      undo: async () => {
        if (status === "auto" || status === "review") {
          await decideItem(id, "reopen");
        } else {
          apply(await api.retype(jobId, id, before));
          await load();
        }
      } });
    setNotice(`Now replaced as ${categoryLabel(category).toLowerCase()}.`);
  }, ITEM_CARD);

  // Cancel and Escape take back the whole gesture: the box closes and the text is no longer selected
  // (a selection left behind turns the next press on it into dragging the text away).
  const dismiss = () => {
    setPending(null);
    window.getSelection()?.removeAllRanges();
  };

  const addMissed = () => pending && pending.kind === "mark" && runAs("Replacing it in the version to share…", async () => {
    const { unitId, start, end, text } = pending;
    const category = addCategory;
    const all = everywhere;
    let added: string[] = [];
    const doIt = async () => {
      const before = ids();
      apply(await api.add(jobId, unitId, start, end, category, all));
      added = newIds(before, (await load())?.units, addedByYou);
    };
    await doIt();
    record({ label: `“${text}” marked`, redo: doIt,
      undo: async () => { for (const id of [...added].reverse()) await decideItem(id, "undo"); } });
    setPending(null);
    window.getSelection()?.removeAllRanges();
  });

  const addOnPage = () => pendingBox && runAs("Replacing it in the version to share…", async () => {
    const { page, box } = pendingBox;
    const category = addCategory;
    const all = everywhere;
    let added: string[] = [];
    const doIt = async () => {
      const before = ids();
      apply(await api.addOnPage(jobId, page, box, category, all));
      added = newIds(before, (await load())?.units, addedByYou);
    };
    try {
      await doIt();
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        setPopError(e.message);
        return;
      }
      throw e;
    }
    record({ label: "text marked on the page", redo: doIt,
      undo: async () => { for (const id of [...added].reverse()) await decideItem(id, "undo"); } });
    setPendingBox(null);
  });

  const saveWording = () => pending && pending.kind === "edit" && run(async () => {
    setWorking("Changing the wording…");
    const { unitId, start, end } = pending;
    const text = wording;
    let made: string[] = [];
    const doIt = async () => {
      const before = ids();
      apply(await api.edit(jobId, unitId, start, end, text));
      made = newIds(before, (await load())?.units, (h) => h.category === "WORDING");
    };
    try {
      await doIt();
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        setPopError(e.message);
        return;
      }
      throw e;
    }
    record({ label: "wording changed", redo: doIt,
      undo: async () => { for (const id of made) await decideItem(id, "undo"); } });
    setPending(null);
    window.getSelection()?.removeAllRanges();
    setNotice("Your wording is used in the version to share.");
  });

  const takeBack = () => current && runAs("Updating the version to share…", async () => {
    const it = current;
    let id = it.finding_id;
    await decideItem(id, "undo");
    if (it.category !== "WORDING") {
      record({ label: `“${it.original}” taken back`,
        undo: async () => {
          const before = ids();
          apply(await api.add(jobId, it.unit_id, it.start, it.end, it.category, false));
          id = newIds(before, (await load())?.units, addedByYou)[0] ?? id;
        },
        redo: () => decideItem(id, "undo") });
    }
    setSelected(null);
  });

  const cover = (page: number, box: Box) => runAs("Covering that area…", async () => {
    let made: string | null = null;
    const doIt = async () => {
      const before = new Set(areasRef.current.map((a) => a.area_id));
      apply(await api.cover(jobId, page, box));
      made = ((await load())?.areas ?? []).find((a) => !before.has(a.area_id))?.area_id ?? null;
    };
    await doIt();
    record({ label: "area covered", redo: doIt,
      undo: async () => { if (made) { apply(await api.uncover(jobId, made)); await load(); } } });
  });

  const uncover = (areaId: string) => runAs("Uncovering that area…", async () => {
    const area = areasRef.current.find((a) => a.area_id === areaId);
    let id = areaId;
    const doIt = async () => { apply(await api.uncover(jobId, id)); await load(); };
    await doIt();
    if (area) {
      record({ label: "area uncovered", redo: doIt,
        undo: async () => {
          const before = new Set(areasRef.current.map((a) => a.area_id));
          apply(await api.cover(jobId, area.page, area.box));
          id = ((await load())?.areas ?? []).find((a) => !before.has(a.area_id))?.area_id ?? id;
        } });
    }
  });

  const ACTION_WORDING: Record<string, (name: string) => string> = {
    age_band: (name) => `Group “${name}” in ten-year bands`,
    decade: (name) => `Show “${name}” as decades`,
    drop: (name) => `Leave “${name}” out`,
  };
  const coarsen = (sheet: number, column: number, action: string, name: string) => runAs("Changing that column…", async () => {
    let made: string[] = [];
    const doIt = async () => {
      const before = ids();
      apply(await api.coarsen(jobId, sheet, column, action));
      made = newIds(before, (await load())?.units, (h) => h.category === "WORDING");
    };
    await doIt();
    if (made.length <= 200) {
      record({ label: ACTION_WORDING[action](name).toLowerCase(), redo: doIt,
        undo: async () => { for (const id of made) apply(await api.decide(jobId, id, "undo")); await load(); } });
    }
    setNotice(`${ACTION_WORDING[action](name)}: done in the version to share.`);
  });

  /** Hovering the original shows which word a click would mark; a click marks that word. */
  const trackHover = (e: MouseEvent) => {
    if (!reviewingRef.current || e.buttons) return;
    const range = wordAt(e.clientX, e.clientY);
    hover.current?.show(range ? range.getBoundingClientRect() : null);
  };
  const pressed = (e: MouseEvent) => {
    pressAt.current = e.button === 0 ? { x: e.clientX, y: e.clientY } : null;
  };
  const released = (e: MouseEvent) => {
    if (!reviewingRef.current) return;
    const down = pressAt.current;
    pressAt.current = null;
    // A click whose pointer slipped a few pixels selects a letter or two: it is still a click. In the
    // original it marks the word under the press; in the version to share it opens nothing. A double
    // click, a Shift click and a real drag keep the selection they made.
    const slipped = e.detail === 1 && !e.shiftKey && slippedClick(down, { x: e.clientX, y: e.clientY });
    const target = e.target as HTMLElement;
    if (target.closest(".cell.red")) {
      if (slipped) {
        window.getSelection()?.removeAllRanges();
        return;
      }
      const s = selectionIn("data-shared");
      const unit = s && units.find((u) => u.unit_id === s.unitId);
      if (!s || !unit) return;
      const [start, end] = sharedToOriginal(unit, s.start, s.end);
      if (end <= start) return;
      setPending({ kind: "edit", unitId: s.unitId, start, end, text: s.text,
        replaces: sliceCodePoints(unit.original, start, end), at: s.at });
      setWording(s.text);
      setPopError(null);
      setSelected(null);
      hover.current?.show(null);
      return;
    }
    const sel = window.getSelection();
    if (sel && slipped) {
      const range = down && wordAt(down.x, down.y);
      sel.removeAllRanges();
      if (range) sel.addRange(range);
    } else if (sel && sel.isCollapsed) {
      const range = wordAt(e.clientX, e.clientY);
      if (range) {
        sel.removeAllRanges();
        sel.addRange(range);
      }
    }
    const p = selectionIn("data-unit");
    if (p) {
      setPending({ kind: "mark", ...p });
      setPopError(null);
      setSelected(null);
      hover.current?.show(null);
    }
  };

  const approve = () => runAs("Approving…", async () => {
    apply(await api.approve(jobId));
    setPast([]);
    setFuture([]);
  }, SHARE_STEP);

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

  // Keyboard (D-46): J and K move between items, H hides and S shows the picked one, Ctrl+Z takes a
  // step back and Ctrl+Shift+Z (or Ctrl+Y) does it again, Escape closes what is open.
  const keys = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keys.current = (e: KeyboardEvent) => {
    const target = e.target as HTMLElement | null;
    if (target && (target.closest("input, textarea, select, [contenteditable=true]"))) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey && (e.key.toLowerCase() === "z" || e.key.toLowerCase() === "y")) {
      if (!reviewingRef.current) return;
      e.preventDefault();
      if (e.key.toLowerCase() === "y" || e.shiftKey) redo();
      else undo();
      return;
    }
    if (mod || e.altKey) return;
    if (e.key === "Escape") {
      if (pending) window.getSelection()?.removeAllRanges();
      setPending(null);
      setPendingBox(null);
      setSelected(null);
      return;
    }
    const list = itemsRef.current;
    if (!list.length) return;
    const at = list.findIndex((i) => i.finding_id === selected);
    if (e.key === "j" || e.key === "k") {
      e.preventDefault();
      const next = e.key === "j" ? (at + 1) % list.length : (at <= 0 ? list.length - 1 : at - 1);
      pick(list[next].finding_id);
    } else if ((e.key === "h" || e.key === "s") && current && reviewingRef.current && current.status !== "added_by_user") {
      e.preventDefault();
      const already = e.key === "h" ? ["auto", "removed_by_user"].includes(current.status) : current.status === "kept_by_user";
      if (!already && !busy) void decide(e.key === "h" ? "remove" : "keep");
    }
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  reviewingRef.current = job?.state === "NEEDS_REVIEW";
  if (!job || stopped) {
    return (
      <div className="page">
        {stopped || error ? (
          <div className="banner stop" role="alert">
            <p>{stopped ?? error}</p>
            <button onClick={() => onClose(Boolean(stopped))}>Back to files</button>
          </div>
        ) : <p className="loading" role="status"><Spinner />Opening the file…</p>}
      </div>
    );
  }
  if (job.state === "PROCESSING") {
    const { done = 0, total = 0, queued = 0 } = job.progress ?? {};
    const share = total ? Math.round((done / total) * 100) : 0;
    return (
      <div className="page">
        <div className="card progress-card" role="status" aria-live="polite">
          <h2><Spinner />{queued ? "Waiting to be checked" : "Checking the file"}</h2>
          <p><strong title="Shown only on this computer">{fileName}</strong></p>
          <div className="bar" aria-hidden="true"><span style={{ width: `${queued ? 0 : Math.max(3, share)}%` }} /></div>
          <p className="muted">
            {queued ? `${queued === 1 ? "1 file is" : `${queued} files are`} checked first.`
              : total ? `${share}% done. Reading and checking every part of the file, on this computer only.` : "Reading the file…"}
          </p>
          <div className="actions">
            <button onClick={() => onClose(false)}>Check another file meanwhile</button>
            <button className="link danger" onClick={discard}>Stop and discard</button>
          </div>
        </div>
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
  const onPages = layout === "pages" && pages.length > 0;
  const sharedVersion = job.source_type === "pdf" ? "download" : "shared";
  const side = { selected, onPick: pick };

  const hiddenRow = (u: UnitView) => (
    <div className="row" key={u.unit_id}>
      <div className="cell orig">
        {locatorLabel(u.locator) && <div className="marker">{locatorLabel(u.locator)}</div>}
        <span className="block"><UnitText u={u} shared={false} {...side} /></span>
      </div>
      <div className="cell red">
        {locatorLabel(u.locator) && <div className="marker">{locatorLabel(u.locator)}</div>}
        <span className="block"><UnitText u={u} shared {...side} /></span>
      </div>
    </div>
  );

  const hiddenSection = hiddenUnits.length > 0 && (
    <div className="hidden-section">
      <button className="link" onClick={() => setShowHidden(!showHidden)}>
        {showHidden ? "Hide" : "Show"} hidden content ({hiddenUnits.length}): comments, tracked changes, document and picture
        details. Not included in the download.
      </button>
      {showHidden && hiddenUnits.map(hiddenRow)}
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
        <section className={`panes show-${show}${isSheet ? " is-sheet" : ""}`} aria-label="Original and shared version side by side">
          <div className="toolbar" role="toolbar" aria-label="View and tools">
            {pages.length > 0 && (
              <span className="seg" role="group" aria-label="Layout">
                <button className={!onPages ? "on" : ""} aria-pressed={!onPages} onClick={() => setLayout("text")}>Text</button>
                <button className={onPages ? "on" : ""} aria-pressed={onPages} onClick={() => setLayout("pages")}>Pages</button>
              </span>
            )}
            <span className="seg" role="group" aria-label="Show">
              <button className={show === "both" ? "on" : ""} aria-pressed={show === "both"} onClick={() => setShow("both")}>Side by side</button>
              <button className={show === "orig" ? "on" : ""} aria-pressed={show === "orig"} onClick={() => setShow("orig")}>Original</button>
              <button className={show === "red" ? "on" : ""} aria-pressed={show === "red"} onClick={() => setShow("red")}>To share</button>
            </span>
            {onPages && reviewing && (
              <span className="seg tools" role="group" aria-label="Tool">
                <button className={tool === "select" ? "on" : ""} aria-pressed={tool === "select"} onClick={() => setTool("select")}
                  title="Click an item on the page to see and change it">Select</button>
                <button className={tool === "mark" ? "on" : ""} aria-pressed={tool === "mark"} onClick={() => setTool("mark")}
                  title="Draw a box round words the check missed, on the page as uploaded">Mark text</button>
                <button className={tool === "cover" ? "on" : ""} aria-pressed={tool === "cover"} onClick={() => setTool("cover")}
                  title="Draw a box over a signature, a photo or handwriting, on the page to share">Cover area</button>
              </span>
            )}
            <span className="spacer" />
            {reviewing && (
              <span className="seg history" role="group" aria-label="Undo and redo">
                <button disabled={busy || past.length === 0} onClick={undo}
                  title={past.length ? `Take back: ${past[past.length - 1].label} (Ctrl+Z)` : "Nothing to take back"}>↶ Undo</button>
                <button disabled={busy || future.length === 0} onClick={redo}
                  title={future.length ? `Do again: ${future[future.length - 1].label} (Ctrl+Shift+Z)` : "Nothing to do again"}>↷ Redo</button>
              </span>
            )}
          </div>
          {!onPages && (
            <div className="row head">
              <div className="cell head-orig">Original <span className="muted">stays on this computer</span></div>
              <div className="cell head-red">Version to share</div>
            </div>
          )}
          {onPages ? (
            <div className="scroll" ref={scroller} onScroll={keepPlace}>
              {reviewing && (
                <p className="muted small page-hint">
                  {tool === "select" && "Click an item on the page as uploaded to see it and change it. Choose Mark text or Cover area to draw on a page."}
                  {tool === "mark" && "Draw a box round words the check missed on the page as uploaded. They are replaced everywhere they are shared."}
                  {tool === "cover" && "Draw a box over anything on the page to share that must not be shared, such as a signature, a photo or handwriting. Click a covered area to uncover it."}
                </p>
              )}
              <PageView jobId={jobId} pages={pages} boxes={pageBoxes} areas={areas} items={byId} selected={selected}
                reviewing={reviewing && !busy} revision={revision} tool={reviewing ? tool : "select"} show={show}
                sharedVersion={sharedVersion} onPick={pick} onCover={cover} onUncover={uncover}
                onMark={(page, box, at) => { setPendingBox({ page, box, at }); setPopError(null); setPending(null); }} />
              {hiddenSection}
            </div>
          ) : (
          <div
            className={`scroll${reviewing ? " can-mark" : ""}`}
            ref={scroller}
            onMouseMove={trackHover}
            onMouseLeave={() => hover.current?.show(null)}
            onScroll={() => { hover.current?.show(null); keepPlace(); }}
            onMouseDown={pressed}
            onMouseUp={released}
          >
            <HoverWord ref={hover} hidden={!reviewing || pending !== null} />
            {reviewing ? (
              <p className="muted small page-hint mark-hint">
                Missed something? Click a word, or drag over any text, in the Original to replace it. To change the
                wording that is shared, select it in the Version to share.
              </p>
            ) : job.state === "BLOCKED" ? (
              <p className="muted small page-hint mark-hint">Marking is off while this file can't be shared.</p>
            ) : null}
            {isSheet ? <SheetGrid units={visible} {...side} /> : <DocBlocks units={visible} {...side} />}
            {hiddenSection}
          </div>
          )}
        </section>
        )}

        {showWorking && working && <div className="toast"><Working>{working}</Working></div>}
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
            {edits > 0 && <p className="muted small">{edits === 1 ? "1 passage" : `${edits} passages`} in your own wording.</p>}
          </div>

          {pending && pending.kind === "mark" && reviewing && (
            <div className="card floating" role="dialog" aria-label="Mark missed information"
              style={{ left: pending.at.left, top: pending.at.top }}
              onKeyDown={(e) => { if (e.key === "Escape") dismiss(); }}>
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
                <button disabled={busy} onClick={dismiss}>Cancel</button>
              </div>
            </div>
          )}

          {pendingBox && reviewing && (
            <div className="card floating" role="dialog" aria-label="Mark missed information"
              style={{ left: pendingBox.at.left, top: pendingBox.at.top }}
              onKeyDown={(e) => { if (e.key === "Escape") setPendingBox(null); }}>
              <h3>Mark missed information</h3>
              <p className="muted small">The words inside the box you drew on page {pendingBox.page}.</p>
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
              {popError && <p className="field-error" role="alert">{popError}</p>}
              <div className="actions">
                <button className="primary" disabled={busy} onClick={addOnPage}>Replace it</button>
                <button disabled={busy} onClick={() => setPendingBox(null)}>Cancel</button>
              </div>
            </div>
          )}

          {pending && pending.kind === "edit" && reviewing && (
            <div className="card floating wide-pop" role="dialog" aria-label="Change the wording"
              style={{ left: pending.at.left, top: pending.at.top }}
              onKeyDown={(e) => { if (e.key === "Escape") dismiss(); }}>
              <h3>Change the wording</h3>
              <p className="muted small">In place of “{pending.replaces}” in the original. Your wording is checked, and it
                is refused if it names or numbers a person.</p>
              <label>
                New wording
                <textarea value={wording} autoFocus rows={3} maxLength={2000} onChange={(e) => { setWording(e.target.value); setPopError(null); }} />
              </label>
              {popError && <p className="field-error" role="alert">{popError}</p>}
              <div className="actions">
                <button className="primary" disabled={busy} onClick={saveWording}>Use this wording</button>
                <button disabled={busy} onClick={dismiss}>Cancel</button>
              </div>
            </div>
          )}

          {current && (
            <div className="card">
              <h3 tabIndex={-1} data-focus="item"><span className={`dot f-${family(current.category)}`} />{categoryLabel(current.category)}</h3>
              <p className="muted">{current.category === "WORDING" ? "Your wording" : STATUS_WORDING[current.status]}</p>
              {current.status === "review" && <p>{reviewWording(current)}</p>}
              <dl>
                <dt>Original</dt><dd className="quote">“{current.original}”</dd>
                <dt>Shared as</dt><dd className="quote">{current.status === "review" ? "(hidden until you decide)"
                  : current.status === "kept_by_user" ? "(shown as written)"
                    : current.category === "WORDING" && !current.replacement ? "(left out)" : current.replacement}</dd>
              </dl>
              {reviewing && ["auto", "review", "removed_by_user", "kept_by_user"].includes(current.status) && (() => {
                const hidden = current.status === "auto" || current.status === "removed_by_user";
                const shown = current.status === "kept_by_user";
                return (
                  <div className="actions choice" role="group" aria-label="In the version to share">
                    <button className={hidden ? "chosen" : current.status === "review" ? "primary" : ""} aria-pressed={hidden}
                      data-focus="hide" disabled={busy || hidden} onKeyDown={noRepeat} onClick={() => decide("remove")}>{hidden && "✓ "}{HIDE}</button>
                    <button className={shown ? "chosen" : ""} aria-pressed={shown}
                      disabled={busy || shown} onKeyDown={noRepeat} onClick={() => decide("keep")}>{shown && "✓ "}{SHOW}</button>
                  </div>
                );
              })()}
              {reviewing && current.category !== "WORDING" && RETYPABLE.includes(current.status) && (
                <label className="retype">
                  Replace it as
                  <select aria-label="Type of this item" value={current.category} disabled={busy}
                    onChange={(e) => void retype(e.target.value)}>
                    {(ADDABLE.includes(current.category) ? ADDABLE : [current.category, ...ADDABLE]).map((c) => (
                      <option key={c} value={c}>{categoryLabel(c)}</option>
                    ))}
                  </select>
                </label>
              )}
              {reviewing && current.status === "auto" && (
                <p className="muted small">Not identifying, such as a common word? Choose {SHOW}.</p>
              )}
              {reviewing && current.status === "added_by_user" && (
                <div className="actions">
                  <button disabled={busy} onClick={takeBack}>Take back</button>
                </div>
              )}
              {reviewing && <p className="muted small keys">J and K: next and previous item · H: hide · S: show as written</p>}
            </div>
          )}

          {risk?.applies && (
            <div className="card risk">
              <h3>Rows that could point to one person</h3>
              {risk.at_risk === 0 ? (
                <p className="muted">Every row shares its {risk.columns.map((c) => c.name).join(", ")} with at least {risk.k - 1} other rows.</p>
              ) : (
                <>
                  <p>
                    <strong>{risk.at_risk} of {risk.rows} rows</strong> have a combination of {risk.columns.map((c) => c.name).join(", ")} that
                    fewer than {risk.k} rows share, so someone who knows those details could tell who they are.
                  </p>
                  <p className="muted small">Safe Harbor does not require this, but it lowers the chance of recognising a patient.</p>
                  {reviewing && risk.suggestions.length > 0 && (
                    <ul className="risk-steps">
                      {risk.suggestions.slice(0, 3).map((g) => (
                        <li key={`${g.sheet}-${g.column}-${g.action}`}>
                          <button disabled={busy} onClick={() => void coarsen(g.sheet, g.column, g.action, g.name)}>
                            {ACTION_WORDING[g.action](g.name)}
                          </button>
                          <span className="muted small">{g.at_risk_after === 0 ? "no row stands alone after" : `${g.at_risk_after} left`}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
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
                  {pages.length > 0 ? "; on the pages, mark text or cover anything else that must not be shared." : "."}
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
                  <button className="primary wide" data-focus="share" onClick={() => {
                    onSession({ reminded: [...session.reminded, jobId] });
                    focusWhenDrawn(SHARE_STEP);      // the button gives way to the format: the focus follows
                  }}>I understand</button>
                </>
              ) : (
                <>
                  <label>
                    Format
                    <select value={format} data-focus="share" onChange={(e) => { picked.current = true; setFormat(e.target.value); }}>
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
                      {pages.length > 0 && job.source_type === "pdf" && " The Pages view shows each page of it as it will be saved."}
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
