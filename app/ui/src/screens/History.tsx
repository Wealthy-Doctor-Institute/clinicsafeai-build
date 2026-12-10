import { useCallback, useEffect, useMemo, useState, type KeyboardEvent } from "react";
import { Spinner } from "../components/Spinner.tsx";

import { api, ApiError, saveFile } from "../api.ts";
import { categoryName, useT, type Key } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";
import { stateKey } from "../labels.ts";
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

/** Task history (contract 0.4.0, D-35): metadata only. Search matches the task code or the type. */
export function History({ openTask, isOpen, onNewFile }: Props) {
  const { t, language } = useT();
  const [all, setAll] = useState<HistoryRecord[]>([]);
  const [retention, setRetention] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [state, setState] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      const answer = await api.history.list();
      setAll(answer.items);
      setRetention(answer.retention_days);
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
  const when = useMemo(() => new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" }), [language]);

  const exportAudit = async (task: HistoryRecord) => {
    setError(null);
    try {
      const { name, blob } = await api.history.audit(task.task_id);
      await saveFile(name, blob);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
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
  const stateLabel = (r: HistoryRecord) => t(shownState(r));
  const stateBadge = (r: HistoryRecord) => (closed(r) ? "quiet" : badge(r));

  return (
    <div className="page wide">
      <div className="titlebar">
        <div>
          <h1>{t("history.title")}</h1>
          <p className="muted">{t("history.lede")}</p>
        </div>
        {all.length > 0 && <button className="danger-outline" onClick={() => setConfirm(true)}>{t("history.clear")}</button>}
      </div>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {notice && <div className="banner ok" role="status">{notice}</div>}
      {confirm && (
        <div className="banner warn" role="alertdialog">
          <p>{t("history.clear.confirm")}</p>
          <div className="actions">
            <button className="primary" onClick={() => void clear()}>{t("history.clear")}</button>
            <button onClick={() => setConfirm(false)}>✕</button>
          </div>
        </div>
      )}

      <div className="filters">
        <input type="search" value={query} placeholder={t("history.search")} aria-label={t("history.search")}
          maxLength={40} onChange={(e) => setQuery(e.target.value)} />
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label={t("history.col.state")}>
          <option value="">{t("history.all")}</option>
          {SHOWN_STATES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
        </select>
      </div>

      <div className="split">
        <div className="tablewrap">
          <table className="data">
            <thead>
              <tr>
                <th>{t("history.col.task")}</th><th>{t("history.col.created")}</th><th>{t("history.col.source")}</th>
                <th className="num">{t("history.col.found")}</th><th>{t("history.col.state")}</th>
                <th className="num">{t("history.col.left")}</th><th className="num">{t("history.col.downloads")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r, i) => (
                <tr key={r.task_id} className={current?.task_id === r.task_id ? "on" : ""} tabIndex={current?.task_id === r.task_id ? 0 : -1}
                  onClick={() => setSelected(r.task_id)} onKeyDown={(e) => rowKeys(e, i)}>
                  <td className="code">{r.task_id}</td>
                  <td>{when.format(new Date(r.created_at))}</td>
                  <td>{t(`source.${r.source}` as Key)}</td>
                  <td className="num">{r.entities}</td>
                  <td><span className={`badge small ${stateBadge(r)}`}>{stateLabel(r)}</span></td>
                  <td className="num">{closed(r) ? "–" : r.review_open}</td>
                  <td className="num">{r.downloads}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!loaded && <p className="loading empty" role="status"><Spinner />{t("history.loading")}</p>}
          {loaded && items.length === 0 && (query || state ? (
            // Nothing matches: say so, and offer the way back to every task.
            <div className="empty">
              <p className="muted">{t("history.nomatch")}</p>
              <button onClick={() => { setQuery(""); setState(""); }}>{t("history.nomatch.clear")}</button>
            </div>
          ) : <p className="empty muted">{t("history.empty")}</p>)}
        </div>

        <aside className="card details">
          <h3>{t("history.details")}</h3>
          {!current ? (
            <p className="muted">{t("history.choose")}</p>
          ) : (
            <>
              <p className="code big">{current.task_id}</p>
              <span className={`badge small ${stateBadge(current)}`}>{stateLabel(current)}</span>
              <dl className="facts">
                <dt>{t("history.col.source")}</dt><dd>{t(`source.${current.source}` as Key)}</dd>
                <dt>{t("history.col.created")}</dt><dd>{when.format(new Date(current.created_at))}</dd>
                <dt>{t("history.updated")}</dt><dd>{when.format(new Date(current.updated_at))}</dd>
                <dt>{t("history.col.found")}</dt><dd>{current.entities}</dd>
                <dt>{t("history.col.left")}</dt><dd>{current.review_open}</dd>
                <dt>{t("history.kept")}</dt><dd>{current.kept}</dd>
                <dt>{t("history.removed")}</dt><dd>{current.removed}</dd>
                <dt>{t("history.added")}</dt><dd>{current.added}</dd>
                <dt>{t("history.residual")}</dt><dd>{current.residual}</dd>
                <dt>{t("history.col.downloads")}</dt><dd>{current.downloads}{current.last_format ? ` (.${current.last_format})` : ""}</dd>
                <dt>{t("history.version")}</dt><dd>{current.engine_version}</dd>
              </dl>
              {Object.keys(current.by_category).length > 0 && (
                <>
                  <h4>{t("history.by")}</h4>
                  <ul className="counts">
                    {Object.entries(current.by_category).sort((a, b) => b[1] - a[1]).map(([c, n]) => (
                      <li key={c}><span>{categoryName(c, language)}</span><strong>{n}</strong></li>
                    ))}
                  </ul>
                </>
              )}
              {closed(current) && <p className="closed-note">{t("history.closed.note")}</p>}
              <div className="actions">
                {isOpen(current.task_id) && current.state !== "DISCARDED" && (
                  <button className="primary" onClick={() => open(current)}>{t("history.open")}</button>
                )}
                {closed(current) && <button className="primary" onClick={onNewFile}>{t("history.again")}</button>}
                <button onClick={() => void exportAudit(current)}>{t("history.audit")}</button>
              </div>
              <p className="muted small">{t("history.audit.note")}</p>
            </>
          )}
        </aside>
      </div>
      {retention !== null && <p className="muted small">{t(retention === 1 ? "history.retention.one" : "history.retention", { n: retention })}</p>}
    </div>
  );
}

function badge(r: HistoryRecord): string {
  if (r.state === "BLOCKED") return "stop";
  if (r.state === "DISCARDED") return "quiet";
  return r.state === "EXPORTED" || r.state === "APPROVED" || r.gate === "PASS" ? "ok" : "warn";
}
