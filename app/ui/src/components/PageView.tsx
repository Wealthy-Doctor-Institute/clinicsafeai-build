import { useEffect, useRef, useState, type PointerEvent } from "react";

import { api } from "../api.ts";
import { categoryLabel, family, STATUS_WORDING } from "../labels.ts";
import type { Box, CoveredArea, Highlight, PageBox, PageInfo } from "../types.ts";

interface Props {
  jobId: string;
  pages: PageInfo[];
  boxes: PageBox[];
  areas: CoveredArea[];
  items: Map<string, Highlight>;
  selected: string | null;
  reviewing: boolean;
  revision: number;                     // changes whenever the version to share changes
  onPick: (findingId: string) => void;
  onCover: (page: number, box: Box) => void;
  onUncover: (areaId: string) => void;
}

const MIN_SIDE = 4;                     // page units: a click, not an area

/** A box placed over a page picture, in percent of the page, so it follows the picture's size. */
const place = (box: Box, page: PageInfo) => ({
  left: `${(box[0] / page.width) * 100}%`,
  top: `${(box[1] / page.height) * 100}%`,
  width: `${((box[2] - box[0]) / page.width) * 100}%`,
  height: `${((box[3] - box[1]) / page.height) * 100}%`,
});

/** A page picture fetched with the launch token. Patient data: it lives in a blob URL only while
 * the page is on screen and is released when it leaves (or the file closes). */
function PagePicture({ jobId, page, version, revision, alt }: {
  jobId: string; page: number; version: "original" | "shared"; revision: number; alt: string;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const el = holder.current;
    if (!el) return undefined;
    const watch = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { rootMargin: "600px" });
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (!visible) return undefined;
    let live = true;
    let made: string | null = null;
    api.page(jobId, page, version).then((blob) => {
      if (!live) return;
      made = URL.createObjectURL(blob);
      setUrl(made);
    }).catch(() => undefined);
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [jobId, page, version, revision, visible]);
  return (
    <div ref={holder} className="page-picture">
      {url ? <img src={url} alt={alt} draggable={false} /> : <div className="page-wait muted">Loading the page…</div>}
    </div>
  );
}

/** The pages of a PDF or a picture file, as uploaded (with the items found) and as they will be
 * shared. On the shared side the reviewer can drag over anything that must not be shared, such as
 * a signature, a photo or handwriting, to cover it; clicking a covered area offers to uncover it. */
export function PageView(p: Props) {
  const [drawing, setDrawing] = useState<{ page: number; start: [number, number]; box: Box } | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [large, setLarge] = useState(false);

  const at = (e: PointerEvent<HTMLDivElement>, page: PageInfo): [number, number] => {
    const r = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * page.width, ((e.clientY - r.top) / r.height) * page.height];
  };

  return (
    <div className={`pages${large ? " large" : ""}`}>
      <div className="page-tools">
        <button type="button" aria-pressed={large} onClick={() => setLarge(!large)}>
          {large ? "Show pages side by side" : "Show pages larger"}
        </button>
      </div>
      {p.pages.map((page) => (
        <div className="page-row" key={page.number}>
          <div className="marker">Page {page.number}</div>
          <div className="page-pair" style={{ ["--ratio" as string]: `${page.width} / ${page.height}` }}>
            {large && <div className="marker">As uploaded</div>}
            <div className="page-frame">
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
                    onClick={() => p.onPick(b.finding_id)} />
                );
              })}
            </div>
            {large && <div className="marker">As it will be shared</div>}
            <div
              className={`page-frame shared${p.reviewing ? " can-cover" : ""}`}
              onPointerDown={(e) => {
                if (!p.reviewing || e.button !== 0 || (e.target as HTMLElement).closest(".parea")) return;
                e.currentTarget.setPointerCapture(e.pointerId);
                const s = at(e, page);
                setDrawing({ page: page.number, start: s, box: [s[0], s[1], s[0], s[1]] });
                setChosen(null);
              }}
              onPointerMove={(e) => {
                if (!drawing || drawing.page !== page.number) return;
                const [x, y] = at(e, page);
                const [sx, sy] = drawing.start;
                setDrawing({ ...drawing, box: [Math.min(sx, x), Math.min(sy, y), Math.max(sx, x), Math.max(sy, y)] });
              }}
              onPointerUp={() => {
                if (!drawing || drawing.page !== page.number) return;
                const box = drawing.box;
                setDrawing(null);
                if (box[2] - box[0] >= MIN_SIDE && box[3] - box[1] >= MIN_SIDE) p.onCover(page.number, box);
              }}
            >
              <PagePicture jobId={p.jobId} page={page.number} version="shared" revision={p.revision}
                alt={`Page ${page.number} as it will be shared`} />
              {p.areas.filter((a) => a.page === page.number).map((a) => (
                <div key={a.area_id} className={`parea${chosen === a.area_id ? " sel" : ""}`} style={place(a.box, page)}
                  role="button" tabIndex={0} aria-label="Area you covered" title="Area you covered"
                  onClick={() => setChosen(chosen === a.area_id ? null : a.area_id)}
                  onKeyDown={(e) => { if (e.key === "Enter") setChosen(a.area_id); }}>
                  {chosen === a.area_id && p.reviewing && (
                    <button type="button" className="uncover" onClick={(e) => { e.stopPropagation(); setChosen(null); p.onUncover(a.area_id); }}>
                      Uncover
                    </button>
                  )}
                </div>
              ))}
              {drawing && drawing.page === page.number && <div className="pdraw" style={place(drawing.box, page)} />}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
