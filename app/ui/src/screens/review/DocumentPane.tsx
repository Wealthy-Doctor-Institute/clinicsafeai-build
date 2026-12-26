import { useState, type ReactNode, type Ref, type RefObject } from "react";

import { UnitText } from "../../components/DocPanes.tsx";
import { Icon } from "../../components/Icon.tsx";
import { type MapHandle, MapStrip } from "../../components/MapStrip.tsx";
import type { PageTool } from "../../components/PageView.tsx";
import { locatorLabel } from "../../labels.ts";
import type { SheetShow } from "../../sheet.ts";
import type { UnitView } from "../../types.ts";

interface Picks {
  selected: string | null;
  onPick: (id: string) => void;
}

/** One cell of a spreadsheet read as text, with its place. */
export function PartRow({ u, selected, onPick }: Picks & { u: UnitView }) {
  const where = locatorLabel(u.locator);
  return (
    <div className="row part">
      <div className="cell orig">
        {where && <span className="marker">{where}</span>}
        <span className="block"><UnitText u={u} shared={false} selected={selected} onPick={onPick} /></span>
      </div>
      <div className="cell red"><span className="block"><UnitText u={u} shared selected={selected} onPick={onPick} /></span></div>
    </div>
  );
}

/** Comments, tracked changes, properties and picture details: counted at the foot of the document and
 * read there when it is opened. None of it is in the download. */
function HiddenContent({ units, selected, onPick }: Picks & { units: UnitView[] }) {
  const [open, setOpen] = useState(false);
  return (
    <section className={`hidden-section${open ? " open" : ""}`}>
      <button className="quiet" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={open ? "down" : "right"} />Hidden content ({units.length})
      </button>
      {open && <span className="muted">Left out of the download</span>}
      {open && (
        <dl className="hidden-rows">
          {units.map((u) => (
            <div className="row" key={u.unit_id}>
              <dt className="marker">{locatorLabel(u.locator)}</dt>
              <dd className="cell orig"><UnitText u={u} shared={false} selected={selected} onPick={onPick} /></dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

interface Props extends Picks {
  show: SheetShow;
  isSheet: boolean;
  warnings: string[];
  hidden: UnitView[];
  /** The two tools of a page; null where the text itself is clicked. */
  tools: { tool: PageTool; onTool: (tool: PageTool) => void } | null;
  reviewing: boolean;
  scroller: RefObject<HTMLDivElement | null>;
  map: Ref<MapHandle>;
  handlers: Record<string, unknown>;
  /** The Find field, while it is open. */
  find: ReactNode;
  children: ReactNode;
}

/** The document: what was uploaded on the left, what will be shared on the right. Each tool stands over
 * the side it draws on. */
export function DocumentPane(p: Props) {
  const toggle = (tool: PageTool) => p.tools?.onTool(p.tools.tool === tool ? "select" : tool);
  const marking = p.tools?.tool === "mark";
  const covering = p.tools?.tool === "cover";
  return (
    <section className={`panes show-${p.show}${p.isSheet ? " is-sheet" : ""}`} aria-label="Original and shared version side by side">
      {p.warnings.length > 0 && <div className="banner warn strip">{p.warnings.map((w) => <p key={w}>{w}</p>)}</div>}
      <div className="canvas">
        {p.find}
        <div className={`scroll${p.reviewing && !p.tools ? " can-mark" : ""}`} ref={p.scroller} {...p.handlers}>
          <div className="heads">
            <div className="head-orig">
              <h2>Original</h2>
              {p.reviewing && (p.tools
                ? <button className="tool" aria-pressed={marking} title="Draw a box round words the check missed" onClick={() => toggle("mark")}>Mark text</button>
                : <span className="hint">Click anything missed</span>)}
              {marking && <span className="hint">Draw a box round the words</span>}
            </div>
            <div className="head-red" title={p.reviewing && !p.tools ? "Select words here to change them" : undefined}>
              <h2>To share</h2>
              {p.reviewing && p.tools && (
                <button className="tool" aria-pressed={covering} title="Paint over a signature, a photo or handwriting" onClick={() => toggle("cover")}>Cover area</button>
              )}
              {covering && <span className="hint">Draw a box over what must not be shared</span>}
            </div>
          </div>
          {p.children}
        </div>
        <MapStrip ref={p.map} scroller={p.scroller} />
      </div>
      {p.hidden.length > 0 && <HiddenContent units={p.hidden} selected={p.selected} onPick={p.onPick} />}
    </section>
  );
}
