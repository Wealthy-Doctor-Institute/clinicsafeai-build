import { useEffect, useRef, useState, type PointerEvent } from "react";

import { api } from "../api.ts";
import { isDrawnArea } from "../interaction.ts";
import { categoryLabel, family, STATUS_WORDING } from "../labels.ts";
import type { Box, CoveredArea, Highlight, PageBox, PageInfo } from "../types.ts";

export type PageTool = "select" | "mark" | "cover";
export type Show = "both" | "orig" | "red";

interface Props {
  jobId: string;
  pages: PageInfo[];
  boxes: PageBox[];
  areas: CoveredArea[];
  items: Map<string, Highlight>;
  selected: string | null;
  reviewing: boolean;
  revision: number;                     // changes whenever the version to share changes
  tool: PageTool;
  show: Show;
  sharedVersion: "shared" | "download"; // a PDF shows the page of its PDF download (contract 0.8.0)
  marking: { page: number; box: Box } | null;   // the box whose words are being marked, while its question is open
  onPick: (findingId: string) => void;
  onMark: (page: number, box: Box, at: { left: number; top: number }) => void;
  onCover: (page: number, box: Box) => void;
  onUncover: (areaId: string) => void;
}

const MIN_SIDE = 4;                     // page units: a click, not an area
const MARK_NAMES: Record<string, string> = { face: "Face", barcode: "Barcode", qr: "QR code" };

/** A box placed over a page picture, in percent of the page, so it follows the picture's size. */
const place = (box: Box, page: PageInfo) => ({
  left: `${(box[0] / page.width) * 100}%`,
  top: `${(box[1] / page.height) * 100}%`,
  width: `${((box[2] - box[0]) / page.width) * 100}%`,
  height: `${((box[3] - box[1]) / page.height) * 100}%`,
});

const SETTLE_MS = 250;                  // a page that only passes by while scrolling is not asked for

/** A page picture fetched with the launch token, when the page comes near the view. A request the reader
 * has scrolled past is dropped, so the page in view never waits behind it. Patient data: the picture
 * lives in a blob URL and is released when a newer one takes its place or the file closes. */
function PagePicture({ jobId, page, version, revision, alt }: {
  jobId: string; page: number; version: "original" | "shared" | "download"; revision: number; alt: string;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const opened = useRef(performance.now());
  const shown = useRef("");              // the picture on the screen: its version and revision
  const [near, setNear] = useState(false);
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const el = holder.current;
    if (!el) return undefined;
    const watch = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { root: el.closest(".scroll"), rootMargin: "600px" });
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    const wanted = `${version}:${revision}`;
    if (!near || shown.current === wanted) return undefined;
    const stop = new AbortController();
    const wait = performance.now() - opened.current < 1000 ? 0 : SETTLE_MS;
    const timer = window.setTimeout(() => {
      setFailed(false);
      api.page(jobId, page, version, stop.signal).then((blob) => {
        if (stop.signal.aborted) return;
        shown.current = wanted;
        setUrl(URL.createObjectURL(blob));
      }).catch(() => { if (!stop.signal.aborted) setFailed(true); });
    }, wait);
    return () => { window.clearTimeout(timer); stop.abort(); };
  }, [jobId, page, version, revision, near]);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);
  return (
    <div ref={holder} className="page-picture">
      {url ? <img src={url} alt={alt} draggable={false} />
        : <div className="page-wait muted">{failed ? "This page could not be shown." : "Loading the page…"}</div>}
    </div>
  );
}

interface Drawing {
  page: number;
  side: "orig" | "red";
  start: [number, number];
  box: Box;
}

/** The pages of a PDF or a picture file, as uploaded (with the items found) and as they will be
 * shared. A click picks an item on the page; Mark text draws a box round words the check missed, on the
 * original; Cover area draws a box over anything that must not be shared, such as a signature, a photo
 * or handwriting, on the shared side; clicking a covered area offers to uncover it. */
export function PageView(p: Props) {
  const [drawing, setDrawing] = useState<Drawing | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);

  // Escape lets go of a box being drawn: nothing is marked or covered when the button comes up.
  const isDrawing = drawing !== null;
  useEffect(() => {
    if (!isDrawing) return undefined;
    const stop = (e: globalThis.KeyboardEvent) => { if (e.key === "Escape") setDrawing(null); };
    window.addEventListener("keydown", stop);
    return () => window.removeEventListener("keydown", stop);
  }, [isDrawing]);

  const at = (e: PointerEvent<HTMLDivElement>, page: PageInfo): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = Math.max(0, Math.min(page.width, ((e.clientX - r.left) / r.width) * page.width));
    const y = Math.max(0, Math.min(page.height, ((e.clientY - r.top) / r.height) * page.height));
    return [x, y];
  };
  const drawable = (side: "orig" | "red") => p.reviewing && ((side === "orig" && p.tool === "mark") || (side === "red" && p.tool === "cover"));
  const handlers = (page: PageInfo, side: "orig" | "red") => ({
    onPointerDown: (e: PointerEvent<HTMLDivElement>) => {
      if (!drawable(side) || e.button !== 0 || (e.target as HTMLElement).closest(".parea")) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      const s = at(e, page);
      setDrawing({ page: page.number, side, start: s, box: [s[0], s[1], s[0], s[1]] });
      setChosen(null);
    },
    onPointerMove: (e: PointerEvent<HTMLDivElement>) => {
      if (!drawing || drawing.page !== page.number || drawing.side !== side) return;
      const [x, y] = at(e, page);
      const [sx, sy] = drawing.start;
      setDrawing({ ...drawing, box: [Math.min(sx, x), Math.min(sy, y), Math.max(sx, x), Math.max(sy, y)] });
    },
    onPointerUp: (e: PointerEvent<HTMLDivElement>) => {
      if (!drawing || drawing.page !== page.number || drawing.side !== side) return;
      const box = drawing.box;
      setDrawing(null);
      // A click whose pointer slipped is not a box, however small a pixel is on a large scan.
      const r = e.currentTarget.getBoundingClientRect();
      if (!isDrawnArea(box, MIN_SIDE, r.width / page.width, r.height / page.height)) return;
      if (side === "red") {
        p.onCover(page.number, box);
      } else {
        const left = Math.max(12, Math.min(e.clientX, window.innerWidth - 360));
        const top = e.clientY + 280 < window.innerHeight ? e.clientY + 10 : Math.max(12, e.clientY - 290);
        p.onMark(page.number, box, { left, top });
      }
    },
    // The system took the pointer (a touch turned into scrolling, a window came up): draw nothing.
    onPointerCancel: () => setDrawing(null),
  });

  return (
    <div className={`pages show-${p.show}`}>
      {p.pages.map((page) => (
        <div className="page-row" key={page.number} data-page={page.number}>
          {p.pages.length > 1 && <div className="marker">Page {page.number}</div>}
          <div className="page-pair" style={{ ["--ratio" as string]: `${page.width} / ${page.height}` }}>
            {p.show !== "red" && (
              <div className={`page-frame orig${drawable("orig") ? " can-draw" : ""}`} {...handlers(page, "orig")}>
                <PagePicture jobId={p.jobId} page={page.number} version="original" revision={0}
                  alt={`Page ${page.number} as uploaded`} />
                {p.boxes.filter((b) => b.page === page.number).map((b, i) => {
                  const item = p.items.get(b.finding_id);
                  if (!item) return null;
                  return (
                    <button key={`${b.finding_id}-${i}`} type="button"
                      className={`pbox f-${family(item.category)} s-${item.status}${p.selected === b.finding_id ? " sel" : ""}`}
                      style={place(b.box, page)} data-finding={b.finding_id}
                      title={`${categoryLabel(item.category)} · ${STATUS_WORDING[item.status] ?? ""}`}
                      aria-label={`${categoryLabel(item.category)}, ${STATUS_WORDING[item.status] ?? ""}`}
                      onPointerDown={(e) => { if (p.tool !== "mark") e.stopPropagation(); }}
                      onClick={() => p.onPick(b.finding_id)} />
                  );
                })}
                {(page.marks ?? []).map((m, i) => (
                  <div key={`m${i}`} className={`pmark k-${m.kind}`} style={place(m.box, page)}
                    title={`${MARK_NAMES[m.kind]}: painted over in every PDF or picture download`}>
                    <span>{MARK_NAMES[m.kind]}</span>
                  </div>
                ))}
                {drawing && drawing.page === page.number && drawing.side === "orig" && <div className="pdraw mark" style={place(drawing.box, page)} />}
                {!drawing && p.marking?.page === page.number && <div className="pdraw mark" style={place(p.marking.box, page)} />}
              </div>
            )}
            {p.show !== "orig" && (
              <div className={`page-frame shared${drawable("red") ? " can-cover" : ""}`} {...handlers(page, "red")}>
                <PagePicture jobId={p.jobId} page={page.number} version={p.sharedVersion} revision={p.revision}
                  alt={`Page ${page.number} as it will be shared`} />
                {p.areas.filter((a) => a.page === page.number).map((a) => (
                  <div key={a.area_id} className={`parea${chosen === a.area_id ? " sel" : ""}`} style={place(a.box, page)}
                    role="button" tabIndex={0} aria-label="Area you covered" title="You covered this area. Click to change that."
                    onClick={() => setChosen(chosen === a.area_id ? null : a.area_id)}
                    onKeyDown={(e) => { if (e.key === "Enter") setChosen(a.area_id); }}>
                    {chosen === a.area_id && p.reviewing && (
                      <button type="button" className="uncover" onClick={(e) => { e.stopPropagation(); setChosen(null); p.onUncover(a.area_id); }}>
                        Uncover
                      </button>
                    )}
                  </div>
                ))}
                {drawing && drawing.page === page.number && drawing.side === "red" && <div className="pdraw" style={place(drawing.box, page)} />}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
