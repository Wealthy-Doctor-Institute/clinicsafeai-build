import { useMemo, useState, type ReactNode } from "react";

import { Icon } from "../../components/Icon.tsx";
import { Spectrum } from "../../components/Spectrum.tsx";
import { Working } from "../../components/Spinner.tsx";
import { categoryLabel, type Family, FAMILY_LABEL, reasonWording } from "../../labels.ts";
import { checkCounter, type CheckGroup } from "../../review_groups.ts";
import { type ColumnFacts, letters } from "../../sheet.ts";
import type { Job, TableRisk } from "../../types.ts";
import { COARSER, type Item, type ReplacedValue, replacedValues, type Said } from "./model.ts";
import { type ItemActions, OpenItem, type Reach, SettledItem } from "./PickedItem.tsx";

/** Why the file can't be shared and what to do about it. A part named by the engine takes the place of
 * the general sentence about unread parts. */
function Blocked({ job }: { job: Job }) {
  const reasons = Object.entries(job.gate_reasons ?? {}).filter(([code]) => code !== "unsupported_content" || !job.unsupported.length);
  return (
    <div className="banner stop" role="alert">
      {[...job.unsupported, ...reasons.map(([code, n]) => reasonWording(code, n))].map((text) => <p key={text}>{text}</p>)}
      {job.unsupported.length > 0 && <p>Remove {job.unsupported.length === 1 ? "it" : "them"} from the file, save it and add it again.</p>}
    </div>
  );
}

/** The values still to check, one row each (D-53). The picked one is open in its place in the list. */
function CheckList({ groups, current, reach, onPick, ...actions }: ItemActions & {
  groups: CheckGroup<Item>[]; current: Item | null; reach: Reach; onPick: (id: string) => void;
}) {
  return (
    <section className="tocheck">
      <h2 className="sr" aria-live="polite">{checkCounter(groups)}</h2>
      <ol className="checklist">
        {groups.map((g) => {
          const mine = current !== null && g.places.some((p) => p.finding_id === current.finding_id);
          return (
            <li key={g.key} className={mine ? "open" : ""}>
              <button className="item" aria-expanded={mine} data-focus={mine ? "item" : undefined} onClick={() => onPick(g.first.finding_id)}>
                <span className="quote">{g.first.original}</span>
                {!mine && <span className="kind">{g.places.length > 1 ? `${g.places.length} places` : categoryLabel(g.first.category)}</span>}
              </button>
              {mine && <OpenItem item={current} reach={reach} {...actions} />}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

const figure = (n: number) => n.toLocaleString("en");

const FEW = 40;                    // so many different values are listed at once; more wait behind their type
const FIRST_SHOWN = 60;
const MOST_SHOWN = 1000;

/** The values of one type, each once: a click goes to its first place, another click to the next. */
function Values({ values, current, onPick }: { values: ReplacedValue[]; current: Item | null; onPick: (id: string) => void }) {
  const [all, setAll] = useState(false);
  const shown = values.slice(0, all ? MOST_SHOWN : FIRST_SHOWN);
  return (
    <ul className="values">
      {shown.map((v) => {
        const at = current ? v.places.indexOf(current.finding_id) : -1;
        return (
          <li key={v.key}>
            <button className={at >= 0 ? "on" : ""} title={v.places.length > 1 ? `In ${v.places.length} places: click again for the next one` : undefined}
              onClick={() => onPick(v.places[(at + 1) % v.places.length])}>
              <span className="quote">{v.original}</span>
              {v.places.length > 1 && <span className="figures times">{at >= 0 ? `${at + 1}/${v.places.length}` : `×${figure(v.places.length)}`}</span>}
              <span className="code">{v.replacement}</span>
            </button>
          </li>
        );
      })}
      {values.length > shown.length && (all ? <li className="muted more">The first {figure(MOST_SHOWN)}. Find (Ctrl+F) reaches the rest.</li>
        : <li><button className="more" onClick={() => setAll(true)}>Show all {figure(values.length)}</button></li>)}
    </ul>
  );
}

/** What was replaced, by type, with every value under its type; also the legend of the colours in the
 * document. */
function Counts({ counts, items, wordings, current, onPick }: {
  counts: [Family, number][]; items: Item[]; wordings: number; current: Item | null; onPick: (id: string) => void;
}) {
  const total = counts.reduce((n, [, c]) => n + c, 0);
  const values = useMemo(() => replacedValues(items), [items]);
  const few = [...values.values()].reduce((n, v) => n + v.length, 0) <= FEW;
  const [open, setOpen] = useState<Map<Family, boolean>>(new Map());
  const isOpen = (f: Family) => open.get(f) ?? few;
  return (
    <section className="counts">
      <h2>{total === 0 ? "Nothing was replaced" : <>Replaced<b>{figure(total)}</b></>}</h2>
      {total > 0 && <Spectrum counts={counts} />}
      <ul>
        {counts.map(([f, n]) => (
          <li key={f}>
            <button className="kind-row" aria-expanded={isOpen(f)} onClick={() => setOpen(new Map(open).set(f, !isOpen(f)))}>
              <Icon name={isOpen(f) ? "down" : "right"} size={12} /><span className={`dot f-${f}`} />{FAMILY_LABEL[f]}<b>{figure(n)}</b>
            </button>
            {isOpen(f) && <Values values={values.get(f) ?? []} current={current} onPick={onPick} />}
          </li>
        ))}
        {wordings > 0 && <li><span className="kind-row"><span className="dot f-other" />Your wording<b>{wordings}</b></span></li>}
      </ul>
    </section>
  );
}

/** What the panel knows about the sheet in front. */
export interface SheetFacts {
  facts: ColumnFacts[];
  /** The names of the sheets by their number, in a workbook of several. */
  names: Map<number, string> | null;
  goal: number | null;
  onColumn: (column: number) => void;
}

/** The columns of the sheet in front and what is done to each; a click goes to the column. */
function Columns({ facts, goal, onColumn }: SheetFacts) {
  const changed = facts.filter((f) => f.changed).length;
  return (
    <section className="columns">
      <h2>Columns<span className="muted">{changed} of {facts.length} changed</span></h2>
      <ul>
        {facts.map((f) => (
          <li key={f.column}>
            <button className={`${goal === f.column ? "on" : ""}${f.changed ? "" : " plain"}`} onClick={() => onColumn(f.column)}>
              <span className="letter">{letters(f.column)}</span>
              <span className="file">{f.name || "No name"}</span>
              {f.open > 0 && <b className="open" title={`${f.open} to check`}>{figure(f.open)}</b>}
              {f.replaced.length > 0
                ? <><Spectrum counts={f.replaced} /><span className="figures">{figure(f.replaced.reduce((n, [, c]) => n + c, 0))}</span></>
                : f.open === 0 && <span className="as-is">as written</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Rows of a table that could point to one person (contract 0.9.0), and what would change that. */
function Risk({ risk, names, busy, reviewing, onCoarsen }: {
  risk: TableRisk; names: Map<number, string> | null; busy: boolean; reviewing: boolean; onCoarsen: (sheet: number, column: number, action: string, name: string) => void;
}) {
  const columns = [...new Set(risk.columns.map((c) => c.name))].join(", ");      // each name once, however many sheets have it
  return (
    <section className="risk">
      <p title={`Fewer than ${risk.k} rows share these details. Safe Harbor does not require a change; it lowers the chance that someone recognises a patient.`}>
        <strong>{risk.at_risk} of {risk.rows} rows</strong> could point to one person <span className="muted">({columns})</span>
      </p>
      {reviewing && risk.suggestions.slice(0, 3).map((g) => (
        <button key={`${g.sheet}-${g.column}-${g.action}`} disabled={busy} onClick={() => onCoarsen(g.sheet, g.column, g.action, g.name)}>
          <span className="file">{COARSER[g.action](g.name)}{names?.has(g.sheet) ? ` in ${names.get(g.sheet)}` : ""}</span><span className="muted">{g.at_risk_after === 0 ? "none left" : `${g.at_risk_after} left`}</span>
        </button>
      ))}
    </section>
  );
}

interface Props extends ItemActions {
  job: Job;
  groups: CheckGroup<Item>[];
  current: Item | null;
  reach: Reach;
  counts: [Family, number][];
  items: Item[];
  wordings: number;
  risk: TableRisk | null;
  /** The columns of the sheet in front; null for other files. */
  sheet: SheetFacts | null;
  onPick: (id: string) => void;
  onCoarsen: (sheet: number, column: number, action: string, name: string) => void;
  said: Said | null;
  working: string | null;
  /** The next action, always in view at the bottom: Approve, or Download. */
  children: ReactNode;
}

/** The one panel beside the document: what needs a check, what was replaced, and the next action. */
export function SidePanel({ job, groups, current, reach, counts, items, wordings, risk, sheet, onPick, onCoarsen, said, working, children, ...actions }: Props) {
  const inList = current?.status === "review" && groups.length > 0;
  return (
    <aside className="side" aria-label="Check and share">
      <div className="side-scroll">
        {job.state === "BLOCKED" && <Blocked job={job} />}
        {current && !inList && <SettledItem item={current} {...actions} />}
        {groups.length > 0 && <CheckList groups={groups} current={inList ? current : null} reach={reach} onPick={onPick} {...actions} />}
        <Counts counts={counts} items={items} wordings={wordings} current={current} onPick={onPick} />
        {sheet && sheet.facts.length > 1 && <Columns {...sheet} />}
        {risk?.applies && risk.at_risk > 0 && <Risk risk={risk} names={sheet?.names ?? null} busy={actions.busy} reviewing={actions.reviewing} onCoarsen={onCoarsen} />}
      </div>
      <div className="side-foot">
        {working ? <Working>{working}</Working>
          : said && <p className={`banner ${said.tone}`} role={said.tone === "ok" ? "status" : "alert"}>{said.text}</p>}
        {children}
      </div>
    </aside>
  );
}
