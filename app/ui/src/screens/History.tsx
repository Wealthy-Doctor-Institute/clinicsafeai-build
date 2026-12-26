import { useCallback, useEffect, useMemo, useState, type KeyboardEvent } from "react";

import { daysOf } from "../activity.ts";
import { api, ApiError, saveFile } from "../api.ts";
import { FileIcon } from "../components/Icon.tsx";
import { Spectrum } from "../components/Spectrum.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { focusWhenDrawn } from "../hooks.ts";
import { categoryName, useT, type Key } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";
import { family, familyCounts, stateKey } from "../labels.ts";
import type { HistoryRecord } from "../types.ts";

// The filter lists the states as the State column shows them (QA-032): a file with nothing left to
// check reads "Ready to share", and one left unfinished when the app closed has its own wording.
const SHOWN_STATES: Key[] = ["state.NEEDS_REVIEW", "state.READY", "state.APPROVED", "state.EXPORTED", "state.BLOCKED",
  "state.DISCARDED", "history.state.closed"];

interface Props {
  openTask: (taskId: string) => boolean; // true when the task's file is still open in this session
  isOpen: (taskId: string) => boolean;   // the file is open in this session (files are not kept after closing)
  onNewFile: () => void;
}

/** A task that was still being worked on when ClinicSafeAI closed: its file is gone (not kept on disk). */
const UNFINISHED = new Set(["NEEDS_REVIEW", "APPROVED", "BLOCKED"]);

/** What was found on each of the last days, as bars in the colours of the types. */
function Activity({ records }: { records: HistoryRecord[] }) {
  const { t, language } = useT();
  const days = useMemo(() => daysOf(records, new Date()), [records]);
  const day = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric" }), [language]);
  if (!days.length) return null;
  const most = Math.max(...days.map((d) => d.found), 1);
  return (
    <ol className="activity" aria-label={t("history.activity")}>
      {days.map((d, i) => (
        <li key={d.at.getTime()} title={`${day.format(d.at)}: ${t("history.day", { files: d.files, found: d.found.toLocaleString(language) })}`}>
          <span className="stack" style={{ height: `${(100 * Math.sqrt(d.found)) / Math.sqrt(most)}%` }}>
            {d.counts.map(([f, n]) => <span key={f} className={`f-${f}`} style={{ flexGrow: n }} />)}
          </span>
          <span className="muted">{i === 0 || i === days.length - 1 || (days.length > 12 && i % 7 === 0 && i < days.length - 3) ? day.format(d.at) : ""}</span>
        </li>
      ))}
    </ol>
  );
}

/** Task history (contract 0.4.0, D-35): metadata only. Search matches the task code or the type. */
export function History({ openTask, isOpen, onNewFile }: Props) {
  const { t, language } = useT();
  const [all, setAll] = useState<HistoryRecord[]>([]);
  const [query, setQuery] = useState("");
  const [state, setState] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setAll((await api.history.list()).items);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const closed = (r: HistoryRecord) => !isOpen(r.task_id) && UNFINISHED.has(r.state);
  const shownState = (r: HistoryRecord): Key => (closed(r) ? "history.state.closed" : stateKey(r.state, r.gate));
  // Search and filter work on what the table shows: the task code, the type as worded in the Type
  // column, and the state as worded in the State column.
  const wanted = query.trim().toLowerCase();
  const items = all.filter((r) => (!state || shownState(r) === state)
    && (!wanted || r.task_id.toLowerCase().includes(wanted) || r.source.includes(wanted)
      || t(`source.${r.source}` as Key).toLowerCase().includes(wanted)));
  const current = items.find((r) => r.task_id === selected) ?? items[0] ?? null;
  const when = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }), [language]);

  const exportAudit = async (task: HistoryRecord) => {
    setError(null);
    try {
      const { name, blob } = await api.history.audit(task.task_id);
      await saveFile(name, blob);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const keep = () => {
    setConfirm(false);
    focusWhenDrawn(() => document.querySelector(".titlebar .discard"));
  };
  const clear = async () => {
    setConfirm(false);
    try {
      const { deleted } = await api.history.clear();
      setNotice(t("history.cleared", { n: deleted }));
      setSelected(null);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const open = (task: HistoryRecord) => {
    if (!openTask(task.task_id)) setNotice(t("history.open.gone"));
  };

  // The table is one stop for Tab: Up and Down (Home, End) move to another task and show its details;
  // Enter or Space shows the details of the task in focus.
  const rowKeys = (e: KeyboardEvent<HTMLTableRowElement>, at: number) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setSelected(items[at].task_id);
      return;
    }
    const next = rovingIndex(e.key, at, items.length, { orientation: "vertical", wrap: false });
    if (next === null) return;
    e.preventDefault();
    setSelected(items[next].task_id);
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  };
  /** When a task last changed, if that is not when it was checked. */
  const changed = (r: HistoryRecord) => {
    const [checked, last] = [r.created_at, r.updated_at].map((at) => when.format(new Date(at)));
    return last === checked ? null : last;
  };
  const stateLabel = (r: HistoryRecord) => t(shownState(r));
  const stateBadge = (r: HistoryRecord) => (closed(r) ? "quiet" : badge(r));

  return (
    <div className="page full history">
      <div className="titlebar">
        <h1>{t("history.title")}</h1>
        <input type="search" value={query} placeholder={t("history.search")} aria-label={t("history.search")}
          maxLength={40} onChange={(e) => setQuery(e.target.value)} />
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label={t("history.col.state")}>
          <option value="">{t("history.all")}</option>
          {SHOWN_STATES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
        </select>
        {all.length > 0 && (
          <span className="anchor">
            <button className="quiet discard" onClick={() => setConfirm(!confirm)}>{t("history.clear")}</button>
            {confirm && (
              <div className="popover under" role="alertdialog" aria-label={t("history.clear")}
                onKeyDown={(e) => { if (e.key === "Escape") keep(); }}>
                <p>{t("history.clear.confirm")}</p>
                <div className="pair">
                  <button className="danger" autoFocus onClick={() => void clear()}>{t("history.clear.yes")}</button>
                  <button onClick={keep}>{t("history.clear.no")}</button>
                </div>
              </div>
            )}
          </span>
        )}
      </div>
      {error && <p className="banner stop" role="alert">{error}</p>}
      {notice && <p className="banner ok" role="status">{notice}</p>}

      {all.length > 0 && <Activity records={all} />}
      <div className="split">
        <div className="tablewrap">
          {items.length > 0 && (
            <table className="data rows">
              <thead>
                <tr>
                  <th>{t("history.col.task")}</th><th>{t("history.col.created")}</th><th>{t("history.col.source")}</th>
                  <th className="num">{t("history.col.found")}</th><th className="grow"><span className="sr">{t("history.col.types")}</span></th><th>{t("history.col.state")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r, i) => (
                  <tr key={r.task_id} className={current?.task_id === r.task_id ? "on" : ""} tabIndex={current?.task_id === r.task_id ? 0 : -1}
                    onClick={() => setSelected(r.task_id)} onKeyDown={(e) => rowKeys(e, i)}>
                    <td className="code">{r.task_id}</td>
                    <td>{when.format(new Date(r.created_at))}</td>
                    <td><span className="with-icon"><FileIcon source={r.source} size={18} />{t(`source.${r.source}` as Key)}</span></td>
                    <td className="num">{r.entities.toLocaleString(language)}</td>
                    <td className="grow">{r.entities > 0 && <Spectrum counts={familyCounts(r.by_category)} />}</td>
                    <td><span className={`badge ${stateBadge(r)}`}>{stateLabel(r)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!loaded && <p className="loading empty" role="status"><Spinner />{t("history.loading")}</p>}
          {loaded && items.length === 0 && (query || state ? (
            // Nothing matches: say so, and offer the way back to every task.
            <div className="empty">
              <p>{t("history.nomatch")}</p>
              <button onClick={() => { setQuery(""); setState(""); }}>{t("history.nomatch.clear")}</button>
            </div>
          ) : <p className="empty muted">{t("history.empty")}</p>)}
        </div>

        {current && (
          <aside className="details" aria-label={`${t("history.details")} ${current.task_id}`}>
            {closed(current) && <p className="banner warn">{t("history.closed.note")}</p>}
            <Facts task={current} updated={changed(current)} />
            <div className="actions">
              {isOpen(current.task_id) && current.state !== "DISCARDED" && (
                <button className="primary" onClick={() => open(current)}>{t("history.open")}</button>
              )}
              {closed(current) && <button className="primary" onClick={onNewFile}>{t("history.again")}</button>}
              <button title={t("history.audit.note")} onClick={() => void exportAudit(current)}>{t("history.audit")}</button>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}

/** What the table does not show about a task: what was found, by type, and what the reviewer did. A
 * line that would say zero is left out. */
function Facts({ task, updated }: { task: HistoryRecord; updated: string | null }) {
  const { t, language } = useT();
  const done: [Key, number, string?][] = [
    ["history.col.left", UNFINISHED.has(task.state) ? task.review_open : 0], ["history.kept", task.kept], ["history.removed", task.removed],
    ["history.added", task.added], ["history.residual", task.residual],
    ["history.col.downloads", task.downloads, task.last_format ? ` (.${task.last_format})` : ""],
  ];
  return (
    <>
      <ul className="tally">
        {Object.entries(task.by_category).sort((a, b) => b[1] - a[1]).map(([c, n]) => (
          <li key={c}><span className={`dot f-${family(c)}`} />{categoryName(c, language)}<b>{n.toLocaleString(language)}</b></li>
        ))}
      </ul>
      <ul className="tally">
        {done.filter(([, n]) => n > 0).map(([key, n, more]) => <li key={key}>{t(key)}<b>{n}{more}</b></li>)}
        {updated && <li>{t("history.updated")}<b>{updated}</b></li>}
        <li>{t("history.version")}<b>{task.engine_version}</b></li>
      </ul>
    </>
  );
}

function badge(r: HistoryRecord): string {
  if (r.state === "BLOCKED") return "stop";
  if (r.state === "DISCARDED") return "quiet";
  return r.state === "EXPORTED" || r.state === "APPROVED" || r.gate === "PASS" ? "ok" : "warn";
}
