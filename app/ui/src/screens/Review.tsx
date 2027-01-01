import { useCallback, useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent } from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { noAnswer, useClinic } from "../clinic.ts";
import { copyText } from "../clipboard.ts";
import { DocBlocks } from "../components/DocPanes.tsx";
import { FindBar } from "../components/FindBar.tsx";
import type { MapHandle, Tick } from "../components/MapStrip.tsx";
import { type PageTool, PageView, type Show } from "../components/PageView.tsx";
import { ReportView } from "../components/ReportView.tsx";
import { type Goal, SheetGrid, type Zoom } from "../components/SheetGrid.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { findIn } from "../find.ts";
import { focusWhenDrawn, useDelayed, useFocusReturn } from "../hooks.ts";
import { type Point, scrollMemory, slippedClick } from "../interaction.ts";
import { categoryLabel, GATE, replacementCounts } from "../labels.ts";
import { remember as rememberView, remembered } from "../remember.ts";
import { checkGroups, nextToCheck, openPlaces, stepTargets } from "../review_groups.ts";
import { columnFacts, headerRow, type SheetShow, sheetsOf, ZOOMS } from "../sheet.ts";
import { sliceCodePoints } from "../text.ts";
import type { Box, CoveredArea, Highlight, Job, PageBox, PageInfo, Report, TableRisk, UnitView } from "../types.ts";
import { Checking } from "./review/Checking.tsx";
import { DocumentPane, PartRow } from "./review/DocumentPane.tsx";
import { documentTicks } from "./review/ticks.ts";
import { type HoverHandle, HoverWord } from "./review/HoverWord.tsx";
import {
  COARSER, formatsOf, type Item, itemsOf, PAGE_FORMATS, type Pending, type PendingBox, type Said, sharedToOriginal, staysVisible, type Step,
  TEXT_ONLY,
} from "./review/model.ts";
import { MarkPopover, WordingPopover } from "./review/Popovers.tsx";
import { clearSelection, selectionIn, wordAt } from "./review/selection.ts";
import { ApproveStep, ShareStep } from "./review/ShareStep.tsx";
import { SidePanel } from "./review/SidePanel.tsx";
import { TopBar } from "./review/TopBar.tsx";

const SHEET_SHOWS: SheetShow[] = ["together", "both", "orig", "red"];
const NOTHING = new Set<number>();
const NOT_SAVED = "Not saved: the save window was closed. Press the button again to save the file.";
/** On the clinic's server a download is shared as it is made, before the window asks where to save it. */
const SHARED_NOT_SAVED = "Not saved on this computer: the save window was closed. The file is in Shared files. Press the button again to save it here too.";
/** The file is open no longer: a manager deleted its patient meanwhile. Nothing of it stays on screen, and it leaves the list (R7.4). */
const isGone = (e: unknown) => e instanceof ApiError && e.code === "job_not_found";
const MAX_STEPS = 50;

interface Props {
  jobId: string;
  fileName: string;
  session: { reminded: string[]; clipboardNoteSeen: boolean };
  preferredFormat?: string;      // workstation preference (D-35): "same" or a format, used if this file can have it
  clipboardWarning?: boolean;
  starting?: boolean;            // the models are still being loaded (D-58)
  onSession: (s: Partial<Props["session"]>) => void;
  onJob: (job: Job) => void;
  onClose: (discarded: boolean) => void;
}

/** Where the focus goes after a decision: the safe choice for the item now picked, never Show it as
 * written, or the item itself when the safe choice is already made. */
const AFTER_DECISION = () => document.querySelector("[data-focus='hide']:not(:disabled)") ?? document.querySelector("[data-focus='item']");
/** The picked item. After its type is changed the focus goes here, not back to the type list: a list
 * in focus would take the next J, K, H or S as a type to jump to. */
const PICKED_ITEM = () => document.querySelector("[data-focus='item']");
/** Where the focus goes once the file is approved: the first control of the sharing step. */
const SHARE_STEP = () => document.querySelector("[data-focus='share']");

/** Checks one file and shares it (R2.1-R2.9, R5.1-R5.7, D-46): this part holds the file, the reviewer's
 * steps and the keyboard; the parts it draws are in screens/review. */
export function Review({ jobId, fileName, session, preferredFormat, clipboardWarning = true, starting = false, onSession, onJob, onClose }: Props) {
  const [job, setJob] = useState<Job | null>(null);
  const [units, setUnits] = useState<UnitView[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [picks, setPicks] = useState(0);         // counts picks, so picking the same item again scrolls to it
  const [pending, setPending] = useState<Pending | null>(null);
  const [pendingBox, setPendingBox] = useState<PendingBox | null>(null);
  const [addCategory, setAddCategory] = useState("PATIENT");
  const [everywhere, setEverywhere] = useState(true);
  // Contract 0.12.0 (D-53): a decision covers every open place of the value unless the reviewer
  // asks for one place; and it can be remembered for later files.
  const [allPlaces, setAllPlaces] = useState(true);
  const [remember, setRemember] = useState(true);
  const [wording, setWording] = useState("");
  const hover = useRef<HoverHandle>(null);
  const pressAt = useRef<Point | null>(null);   // where the button went down in the document
  const [pages, setPages] = useState<PageInfo[]>([]);
  const [pageBoxes, setPageBoxes] = useState<PageBox[]>([]);
  const [areas, setAreas] = useState<CoveredArea[]>([]);
  const [layout, setLayout] = useState<"text" | "pages" | null>(null);
  const [sheetText, setSheetText] = useState(false);   // a spreadsheet as a list of cells (2026-12-12)
  const [show, setShow] = useState<Show>("both");      // of a document; a spreadsheet has its own ways below (D-63)
  const [sheetShow, setSheetShow] = useState(() => remembered<SheetShow>("sheet", "together", (v) => SHEET_SHOWS.includes(v as SheetShow)));
  const [zoom, setZoom] = useState(() => remembered<Zoom>("zoom", "auto", (v) => v === "auto" || v === "fit" || (typeof v === "number" && v >= ZOOMS[0] && v <= 2)));
  const [onlyChanged, setOnlyChanged] = useState(false);
  const [tab, setTab] = useState(0);
  const clinic = useClinic();
  const [goal, setGoal] = useState<Goal | null>(null);
  const [finding, setFinding] = useState(false);
  const [words, setWords] = useState("");
  const [hitAt, setHitAt] = useState(0);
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
  const [said, setSaid] = useState<Said | null>(null);
  const [popError, setPopError] = useState<string | null>(null);
  const [discarding, setDiscarding] = useState(false);
  const [stopped, setStopped] = useState<string | null>(null);
  const [silent, setSilent] = useState<string | null>(null);       // nothing answers now: it is asked again
  const [risk, setRisk] = useState<TableRisk | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const map = useRef<MapHandle>(null);
  const reviewingRef = useRef(false);
  const inFlight = useRef(false);           // one piece of work at a time, however fast the clicks
  const focusAfter = useFocusReturn(busy);
  const showWorking = useDelayed(busy && working !== null);
  const note = (text: string) => setSaid({ tone: "ok", text });
  const fail = (text: string) => setSaid({ tone: "stop", text });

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

  const asking = useRef(false);             // one question at a time, however slow the answer
  useEffect(() => {
    asking.current = true;
    load().catch((e: unknown) => {
      if (e instanceof ApiError && noAnswer(e.code)) setSilent(e.message);
      else if (isGone(e)) setStopped((e as ApiError).message);
      else fail(e instanceof ApiError ? e.message : String(e));
    }).finally(() => { asking.current = false; });
    api.health().then((h) => setCanReadPictures(h.text_recognition !== false)).catch(() => undefined);
    // patient data stays in memory only while this screen is open
    return () => { setUnits([]); setPages([]); setPageBoxes([]); setAreas([]); };
  }, [load]);

  // A file still being checked (contract 0.8.0): follow its progress, then open it. A call that nobody answered, on a
  // clinic's network that comes and goes, ends nothing: the check goes on and is asked about again.
  const coming = revision === 0 && (job !== null || silent !== null);
  useEffect(() => {
    if (!coming) return undefined;
    let live = true;
    const timer = window.setInterval(() => {
      if (asking.current) return;
      asking.current = true;
      load().then(() => { if (live) setSilent(null); }, (e: unknown) => {
        if (!live) return;
        if (e instanceof ApiError && noAnswer(e.code)) {
          setSilent(e.message);
          return;
        }
        window.clearInterval(timer);
        setStopped(e instanceof ApiError ? e.message : "This file could not be checked.");
      }).finally(() => { asking.current = false; });
    }, 450);
    return () => { live = false; window.clearInterval(timer); };
  }, [coming, load]);

  const items = useMemo(() => itemsOf(units), [units]);
  const toCheck = items.filter((i) => i.status === "review");
  const groupsToCheck = useMemo(() => checkGroups(items), [items]);
  const current = items.find((i) => i.finding_id === selected) ?? null;
  const places = current && current.status === "review" ? openPlaces(items, current.finding_id) : [];
  // A new item picked: every place, and Keep it hidden remembered unless the word is an ordinary one.
  useEffect(() => {
    setAllPlaces(true);
    setRemember(!itemsRef.current.find((i) => i.finding_id === selected)?.ordinary_word);
  }, [selected]);
  const unchanged = current !== null && staysVisible(current);
  const counts = useMemo(() => replacementCounts(items), [items]);
  const edits = items.filter((i) => i.category === "WORDING").length;
  // Whether discarding would lose work: a decision, a marked word, own wording or a covered area.
  const decided = areas.length > 0 || items.some((i) => i.status !== "auto" && i.status !== "review");
  const byId = useMemo(() => new Map(items.map((i) => [i.finding_id, i as Highlight])), [items]);
  const visible = useMemo(() => units.filter((u) => !u.hidden), [units]);
  const hiddenUnits = useMemo(() => units.filter((u) => u.hidden), [units]);
  const isSheet = job?.source_type === "csv" || job?.source_type === "xlsx";
  const sheets = useMemo(() => (isSheet ? sheetsOf(units) : []), [isSheet, units]);
  const grid = isSheet && !sheetText && sheets.length > 0;
  const front = sheets[Math.min(tab, sheets.length - 1)];
  // The columns of the sheet in front: what is done to each, for the panel and for the grid.
  const namesRow = useMemo(() => {
    const filled = new Map<number, number>();
    for (const u of front?.cells ?? []) filled.set(u.locator.row ?? 0, (filled.get(u.locator.row ?? 0) ?? 0) + 1);
    return headerRow([...filled].sort((a, b) => a[0] - b[0]));
  }, [front]);
  const facts = useMemo(() => (front ? columnFacts(front.cells, namesRow) : []), [front, namesRow]);
  // A column that was once drawn with its codes keeps its two places, so a decision never moves the grid.
  const seenChanged = useRef(new Map<number, Set<number>>());
  const changed = useMemo(() => {
    if (!front) return NOTHING;
    const all = new Set([...(seenChanged.current.get(front.number) ?? []), ...facts.filter((f) => f.changed).map((f) => f.column)]);
    const before = seenChanged.current.get(front.number);
    if (before && before.size === all.size) return before;
    seenChanged.current.set(front.number, all);
    return all;
  }, [front, facts]);
  const itemsRef = useRef<Item[]>([]);
  itemsRef.current = items;
  const areasRef = useRef<CoveredArea[]>([]);
  areasRef.current = areas;

  // The same function for every render, so the document and grid (memoised) are not drawn again for it.
  const sheetsRef = useRef(sheets);
  sheetsRef.current = sheets;
  const going = useRef(false);                 // this drawing goes to a place asked for, not to the last one read
  const pick = useCallback((id: string) => {
    going.current = true;
    setReport(null);                           // an item is looked at in the document
    const at = sheetsRef.current.findIndex((s) => s.cells.some((u) => u.highlights_original.some((h) => h.finding_id === id)));
    if (at >= 0) setTab(at);                   // its sheet comes to the front
    setGoal(null);
    setSelected(id);
    setPending(null);
    setPendingBox(null);
    setPicks((n) => n + 1);
  }, []);
  // The picked item is brought into view once it is drawn; a spreadsheet does that itself (SheetGrid).
  useEffect(() => {
    if (selected === null) return;
    scroller.current?.querySelector(`.row [data-finding="${CSS.escape(selected)}"], .pbox[data-finding="${CSS.escape(selected)}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [picks]);                                 // each pick, also of the same item

  // -- find, columns and the map (D-63) ------------------------------------------------------------------
  const sought = useDeferredValue(words);
  const hits = useMemo(() => (finding ? findIn(visible, sought) : []), [finding, visible, sought]);
  /** Goes to a column of the sheet in front, or to the part of the file a search found. */
  const goTo = useCallback((place: { column?: number; unitId?: string }) => setGoal((g) => ({ n: (g?.n ?? 0) + 1, ...place })), []);
  const goToHit = (at: number) => {
    const hit = hits[at];
    if (!hit) return;
    going.current = true;
    setHitAt(at);
    setSelected(null);
    const sheet = sheets.findIndex((s) => s.cells.some((u) => u.unit_id === hit.unitId));
    if (sheet >= 0) {
      setTab(sheet);
      setOnlyChanged(false);                   // the place may be in a column that is shared as written
    }
    goTo({ unitId: hit.unitId });
  };
  const goToColumn = (column: number) => {
    if (!changed.has(column)) setOnlyChanged(false);
    goTo({ column });
  };
  useEffect(() => { if (hits.length) goToHit(0); else setGoal(null); }, [sought, finding]);   // other words, not a decision
  const closeFind = () => {
    setFinding(false);
    setWords("");
    setGoal(null);
    focusWhenDrawn(() => document.querySelector(".find-open"));
  };
  useEffect(() => {                            // in a document or on its pages; a sheet goes there itself
    if (!goal?.unitId || grid) return;
    const el = scroller.current;
    const id = CSS.escape(goal.unitId);
    const part = [...el?.querySelectorAll<HTMLElement>(`[data-unit="${id}"], [data-shared="${id}"]`) ?? []].find((e) => e.offsetParent !== null);
    const page = units.find((u) => u.unit_id === goal.unitId)?.locator.page;
    (part ?? el?.querySelector(`[data-page="${page ?? 0}"]`))?.scrollIntoView({ block: "center" });
    part?.classList.add("found");
    return () => part?.classList.remove("found");
  }, [goal]);
  const showTicks = useCallback((ticks: Tick[]) => map.current?.show(ticks), []);
  useEffect(() => {
    if (!grid && scroller.current) return documentTicks(scroller.current, showTicks);
    return undefined;
  }, [grid, units, layout, sheetText, show, report, showTicks, pageBoxes]);
  const chooseSheetShow = (next: SheetShow) => {
    setSheetShow(next);
    rememberView("sheet", next);
  };
  const chooseZoom = useCallback((next: Zoom) => {
    setZoom(next);
    rememberView("zoom", next);
  }, []);

  // Where the reader was in this file, in each layout: the document opens there again after the report,
  // after the other layout, or after another file. Numbers only, in memory; Lock clears them.
  const restoredFor = useRef<string | null>(null);
  const placeKey = `${jobId}:${layout ?? "text"}${tab ? `:${tab}` : ""}`;
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) {
      restoredFor.current = null;
      return;
    }
    if (restoredFor.current === placeKey || units.length === 0) return;
    restoredFor.current = placeKey;
    const top = scrollMemory.get(placeKey);
    if (top && !going.current) el.scrollTop = top;
  });
  useEffect(() => { going.current = false; });
  // A file opened for the first time starts at the first item to check, with its two choices in view.
  const started = useRef(false);
  useEffect(() => {
    if (started.current || units.length === 0) return;
    started.current = true;
    if (reviewingRef.current && groupsToCheck.length && !scrollMemory.get(placeKey)) pick(groupsToCheck[0].first.finding_id);
  }, [units]);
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
    setSaid(null);
    try {
      await work();
    } catch (e) {
      if (isGone(e)) setStopped((e as ApiError).message);
      else fail(e instanceof ApiError ? e.message : "Something went wrong. Please try again.");
      if (e instanceof ApiError && e.status === 409) {
        const updated = await load().catch(() => null);
        if (e.code === "export_blocked" || e.code === "download_check") {
          setAttest(false);
          const next = updated?.units.flatMap((u) => u.highlights_original).find((h) => h.status === "review");
          if (next) pick(next.finding_id);
        }
      }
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
      note(`Taken back: ${step.label}.`);
    }, undefined, { nearby: false });
  };
  const redo = () => {
    const step = future[future.length - 1];
    if (!step || busy) return;
    void runAs(`Doing again: ${step.label}…`, async () => {
      await step.redo();
      setFuture((f) => f.slice(0, -1));
      setPast((p) => [...p, step]);
      note(`Done again: ${step.label}.`);
    }, undefined, { nearby: false });
  };

  const decideItem = async (id: string, action: "remove" | "keep" | "undo" | "reopen",
    options: { scope?: "one" | "same"; remember?: boolean } = {}): Promise<Item[]> => {
    apply(await api.decide(jobId, id, action, options));
    return itemsOf((await load())?.units ?? []);
  };
  /** Takes back everything the reviewer added in one step: the engine knows which items go together. */
  const takeBackStep = async (added: string[]) => {
    if (added.length) await decideItem(added[0], "undo", { scope: "same" });
  };
  /** The decision that gives an item back the state it had (D-46). */
  const restoreState = (id: string, status: string) =>
    decideItem(id, status === "removed_by_user" ? "remove" : status === "kept_by_user" ? "keep" : "reopen");

  const decide = (action: "remove" | "keep") => current && runAs("Updating the version to share…", async () => {
    const id = current.finding_id;
    const before = current.status;
    const wasReview = before === "review";
    const word = current.original;
    const together = wasReview && allPlaces && places.length > 1;
    const scope = together ? "same" : "one";
    const kept = remember && wasReview && Boolean(action === "remove" ? current.can_remember : current.ordinary_word);
    const after = await decideItem(id, action, { scope, remember: kept });
    const where = together ? ` in all ${places.length} places` : "";
    record({ label: action === "remove" ? `“${word}” hidden${where}` : `“${word}” shown as written${where}`,
      undo: () => (together ? decideItem(id, "reopen", { scope: "same" }) : restoreState(id, before)),
      redo: () => decideItem(id, action, { scope, remember: kept }) });
    const later = kept ? " Later files will do the same; Settings lists it." : "";
    note((action === "remove" ? `“${word}” stays hidden${where}.` : `“${word}” is now shown as written${where}.`) + later);
    // A review item is settled (D-25): the next one further on is shown. Any other word stays picked,
    // so the change can be seen and changed back.
    pick((wasReview && nextToCheck(after, id)?.finding_id) || id);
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
    note(`Now replaced as ${categoryLabel(category).toLowerCase()}.`);
  }, PICKED_ITEM);

  // Cancel and Escape take back the whole gesture: the box closes and the text is no longer selected
  // (a selection left behind turns the next press on it into dragging the text away).
  const dismiss = () => {
    setPending(null);
    clearSelection();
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
      undo: () => takeBackStep(added) });
    setPending(null);
    clearSelection();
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
      undo: () => takeBackStep(added) });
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
      undo: () => takeBackStep(made) });
    setPending(null);
    clearSelection();
    note("Your wording is used.");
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

  const coarsen = (sheet: number, column: number, action: string, name: string) => runAs("Changing that column…", async () => {
    let made: string[] = [];
    const doIt = async () => {
      const before = ids();
      apply(await api.coarsen(jobId, sheet, column, action));
      made = newIds(before, (await load())?.units, (h) => h.category === "WORDING");
    };
    await doIt();
    record({ label: COARSER[action](name).toLowerCase(), redo: doIt, undo: () => takeBackStep(made) });
    note(`${COARSER[action](name)}: done.`);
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
        clearSelection();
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
  }, SHARE_STEP);

  /** Back to the check after Approve (contract 0.14.0): every decision stays, and it is approved again. */
  const changeAgain = () => runAs("Opening the file for changes…", async () => {
    apply(await api.withdrawApproval(jobId));
    setAttest(false);
    await load();
    note("You can change this file again.");
  }, PICKED_ITEM);

  const download = () => runAs("Preparing the file to share…", async () => {
    const { name, blob } = await api.export(jobId, format, header && TEXT_ONLY.includes(format));
    const saved = await saveFile(name, blob);
    saved ? note(`Saved as ${name}.`) : fail(clinic ? SHARED_NOT_SAVED : NOT_SAVED);
    apply(await api.job(jobId));
  });

  const showReport = () => runAs("Preparing the report…", async () => {
    setReport(await api.report(jobId));
  });

  const reportPdf = () => runAs("Preparing the report PDF…", async () => {
    const { name, blob } = await api.reportPdf(jobId);
    const saved = await saveFile(name, blob);
    saved ? note(`Report saved as ${name}. It contains no patient details.`) : fail(NOT_SAVED);
  });

  const copy = () => runAs("Checking the text once more before copying…", async () => {
    const { blob } = await api.export(jobId, format === "csv" ? "csv" : "txt");   // pictures are copied as text
    if (!(await copyText(await blob.text()))) throw new ApiError("Copying is not available here. Use Download instead.", "copy_failed", 0);
    note(session.clipboardNoteSeen || !clipboardWarning ? "Copied." :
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
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "f" && units.length > 0 && !report) {
      e.preventDefault();
      setFinding(true);
      document.querySelector<HTMLInputElement>(".find input")?.select();
      return;
    }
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
      if (finding && !pending && !pendingBox && selected === null) closeFind();
      if (pending) clearSelection();
      setPending(null);
      setPendingBox(null);
      setSelected(null);
      return;
    }
    const all = itemsRef.current;
    const list = stepTargets(all);                    // one stop per value (D-53)
    if (!list.length) return;
    const mine = all.find((i) => i.finding_id === selected);
    const at = list.findIndex((i) => i.finding_id === selected || (mine?.group != null && i.group === mine.group));
    if (e.key === "j" || e.key === "k") {
      e.preventDefault();
      const next = e.key === "j" ? (at + 1) % list.length : (at <= 0 ? list.length - 1 : at - 1);
      pick(list[next].finding_id);
    } else if ((e.key === "h" || e.key === "s") && current && !unchanged && reviewingRef.current && current.status !== "added_by_user") {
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
  const opening = !job || (job.state !== "PROCESSING" && revision === 0);
  const slow = useDelayed(opening);
  if (!job || stopped || opening) {
    const problem = stopped ?? silent ?? (said?.tone === "stop" ? said.text : null);
    return (
      <div className="page center">
        {problem ? (
          <div className="banner stop" role="alert">
            <p>{problem}</p>
            <button onClick={() => onClose(Boolean(stopped))}>Back to files</button>
          </div>
        ) : slow && <p className="loading" role="status"><Spinner />Opening the file…</p>}
      </div>
    );
  }
  if (job.state === "PROCESSING") return <Checking job={job} fileName={fileName} starting={starting} silent={silent} onLeave={() => onClose(false)} onStop={discard} />;

  const reviewing = job.state === "NEEDS_REVIEW";
  const approved = job.state === "APPROVED" || job.state === "EXPORTED";
  const gate = job.state === "BLOCKED" ? GATE.BLOCK : GATE[job.gate];
  const badge = approved ? { label: job.state === "EXPORTED" ? "Downloaded" : "Approved", tone: "ok" as const } : gate;
  const reasons = Object.keys(job.gate_reasons ?? {});
  // QA-013: after a stopped download with nothing left to decide, reading the file again and
  // confirming once more is what lets the reviewer go on (the next download is checked again).
  const canApprove = toCheck.length === 0 && (job.gate === "PASS"
    || (job.gate === "REVIEW" && reasons.length === 1 && reasons[0] === "export_rescan"));
  const onPages = layout === "pages" && pages.length > 0;
  const side = { selected, onPick: pick };
  const actions = { busy, reviewing, onDecide: (action: "remove" | "keep") => void decide(action),
    onRetype: (category: string) => void retype(category), onTakeBack: () => void takeBack() };
  const layouts = pages.length > 0
    ? { value: onPages ? "pages" : "text", choices: [{ value: "pages", name: "Pages" }, { value: "text", name: "Text" }],
      onChoose: (v: string) => setLayout(v as "pages" | "text") }
    : isSheet ? { value: sheetText ? "text" : "grid", choices: [{ value: "grid", name: "Grid" }, { value: "text", name: "Text" }],
      onChoose: (v: string) => setSheetText(v === "text") }
      : null;
  const marking = reviewing && !onPages;
  const keepOpen = () => {
    setDiscarding(false);
    focusWhenDrawn(() => document.querySelector(".topbar .discard"));
  };

  return (
    <div className="review">
      <TopBar fileName={fileName} badge={badge} layouts={layouts} busy={busy}
        show={grid ? sheetShow : show} oneGrid={grid} onShow={(next) => (grid ? chooseSheetShow(next) : setShow(next as Show))}
        finding={finding} onFind={() => (finding ? closeFind() : setFinding(true))}
        steps={reviewing ? { past, future, onUndo: undo, onRedo: redo } : null}
        reportOpen={report !== null} onReport={() => (report ? setReport(null) : void showReport())}
        onBack={() => onClose(false)} onDiscard={() => (decided ? setDiscarding(!discarding) : void discard())}>
        {discarding && (
          <div className="popover under" role="group" aria-label="Discard this file?"
            onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); keepOpen(); } }}>
            <p>Close this file without sharing it? Your decisions on it are not kept.</p>
            <div className="pair">
              <button className="danger" disabled={busy} autoFocus onClick={discard}>Discard the file</button>
              <button disabled={busy} onClick={keepOpen}>Keep it open</button>
            </div>
          </div>
        )}
      </TopBar>

      <div className="workspace">
        {report ? (
          <section className="panes report-pane" aria-label="Report">
            <div className="heads single">
              <h2>{report.document.policy}</h2>
              <button className="tool" disabled={busy} onClick={reportPdf}>Download report (PDF)</button>
              <button className="tool" onClick={() => setReport(null)}>Back to the file</button>
            </div>
            <div className="scroll"><ReportView report={report} /></div>
          </section>
        ) : (
          <DocumentPane {...side} show={grid ? sheetShow : show} isSheet={grid} map={map} warnings={job.warnings} hidden={hiddenUnits}
            reviewing={reviewing} tools={onPages ? { tool, onTool: setTool } : null} scroller={scroller}
            find={finding && (
              <FindBar words={words} at={hitAt} count={hits.length} scroller={scroller} onWords={setWords} onClose={closeFind}
                onStep={(by) => goToHit((hitAt + by + hits.length) % hits.length)} />
            )}
            handlers={onPages ? { onScroll: keepPlace } : {
              onMouseMove: trackHover, onMouseDown: pressed, onMouseUp: released,
              onMouseLeave: () => hover.current?.show(null), onScroll: () => { hover.current?.show(null); keepPlace(); },
            }}>
            {!onPages && <HoverWord ref={hover} hidden={!marking || pending !== null} />}
            {onPages ? (
              <PageView jobId={jobId} pages={pages} boxes={pageBoxes} areas={areas} items={byId} selected={selected}
                reviewing={reviewing && !busy} revision={revision} tool={reviewing ? tool : "select"} show={show}
                sharedVersion={job.source_type === "pdf" ? "download" : "shared"} marking={pendingBox} onPick={pick} onCover={cover} onUncover={uncover}
                onMark={(page, box, at) => { setPendingBox({ page, box, at }); setPopError(null); setPending(null); }} />
            ) : grid ? (
              <SheetGrid sheets={sheets} tab={sheets.indexOf(front)} onTab={setTab} show={sheetShow} changed={changed} header={namesRow} zoom={zoom} onZoom={chooseZoom}
                onlyChanged={onlyChanged} onOnlyChanged={setOnlyChanged} picks={picks} goal={goal} onTicks={showTicks} {...side} />
            ) : isSheet ? <div className="papers">{visible.map((u) => <PartRow key={u.unit_id} u={u} {...side} />)}</div>
                : <DocBlocks units={visible} {...side} />}
          </DocumentPane>
        )}

        <SidePanel job={job} groups={groupsToCheck} current={current} counts={counts} items={items} wordings={edits} risk={risk}
          sheet={grid ? { facts, names: sheets.length > 1 ? new Map(sheets.map((s) => [s.number, s.name])) : null, goal: goal?.column ?? null, onColumn: goToColumn } : null}
          reach={{ places, allPlaces, onAllPlaces: setAllPlaces, remember, onRemember: setRemember, onPick: pick }}
          onPick={pick} onCoarsen={(...column) => void coarsen(...column)} said={said} working={showWorking ? working : null} {...actions}>
          {reviewing && <ApproveStep job={job} left={groupsToCheck.length} canApprove={canApprove} attest={attest} busy={busy} onAttest={setAttest} onApprove={approve} />}
          {approved && (
            <ShareStep job={job} reminded={session.reminded.includes(jobId)} format={format} firstLine={header}
              canReadPictures={canReadPictures} busy={busy} onFirstLine={setHeader} onDownload={download} onCopy={copy} onChange={changeAgain}
              onReminded={() => {
                onSession({ reminded: [...session.reminded, jobId] });
                focusWhenDrawn(SHARE_STEP);      // the button gives way to the format: the focus follows
              }}
              onFormat={(f) => { picked.current = true; setFormat(f); }} />
          )}
          {job.state === "BLOCKED" && <button className="wide" onClick={() => onClose(false)}>Add the file again</button>}
        </SidePanel>
      </div>

      {reviewing && pending?.kind === "mark" && (
        <MarkPopover text={pending.text} at={pending.at} category={addCategory} everywhere={everywhere} busy={busy} error={null}
          onCategory={setAddCategory} onEverywhere={setEverywhere} onMark={addMissed} onClose={dismiss} />
      )}
      {reviewing && pendingBox && (
        <MarkPopover at={pendingBox.at} category={addCategory} everywhere={everywhere} busy={busy} error={popError}
          onCategory={setAddCategory} onEverywhere={setEverywhere} onMark={addOnPage} onClose={() => setPendingBox(null)} />
      )}
      {reviewing && pending?.kind === "edit" && (
        <WordingPopover replaces={pending.replaces === pending.text ? "" : pending.replaces ?? ""} at={pending.at} wording={wording} busy={busy} error={popError}
          onWording={(text) => { setWording(text); setPopError(null); }} onSave={saveWording} onClose={dismiss} />
      )}
    </div>
  );
}
