import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { patientsLine, pickedAfter, useClinic, type SharedFile, type SharedFiles } from "../clinic.ts";
import { FileIcon } from "../components/Icon.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { useFocusReturn } from "../hooks.ts";
import { useT, type Key } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";

type Work = "original" | "names" | "codes" | "remove";

const SEARCH_MS = 250;           // after the last key: one question for a word, not one for each letter

/** Every approved download of the clinic (D-62): found by patient, by file name or by a code, and had again as it
 * was added, with the real names back in it, or with codes for an AI service. */
export function Shared({ onBringNames }: { onBringNames?: () => void }) {
  const { t, language } = useT();
  const clinic = useClinic();
  const [found, setFound] = useState<SharedFiles | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState<Work | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string; list?: boolean } | null>(null);
  const focusAfter = useFocusReturn(busy !== null);
  const [namesHere, setNamesHere] = useState(false);     // on this computer, from before it worked with the server
  useEffect(() => {
    if (onBringNames) api.connection.get().then((c) => setNamesHere(c.names_here === true), () => undefined);
  }, [onBringNames]);
  const asked = useRef(0);       // the newest search: an older answer that comes later is not shown
  const shown = useRef<string | null>(null);             // the search the list answers

  const load = useCallback(async (q: string) => {
    const mine = ++asked.current;
    try {
      const answer = await api.shared.list(q.trim());
      if (mine !== asked.current) return;
      const typed = shown.current !== q;
      shown.current = q;
      setFound(answer);
      setSelected((picked) => pickedAfter(answer.items, picked, typed));
      setSaid((s) => (s?.list ? null : s));                      // the list is here again: that it was not is over
    } catch (e) {
      if (mine === asked.current) setSaid({ ok: false, list: true, text: e instanceof ApiError ? e.message : String(e) });
    }
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => void load(query), found === null ? 0 : SEARCH_MS);
    return () => window.clearTimeout(timer);
  }, [query, load]);             // eslint-disable-line react-hooks/exhaustive-deps -- the first load is not delayed

  // Coming back to the window: a colleague may have shared a file meanwhile.
  useEffect(() => {
    const again = () => void load(query);
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [query, load]);

  const items = found?.items ?? [];
  const current = items.find((f) => f.file_id === selected) ?? null;
  const when = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }), [language]);
  const manages = clinic?.user.roles.includes("manage") ?? false;

  const work = async (kind: Work, file: SharedFile) => {
    if (busy) return;
    focusAfter();
    setBusy(kind);
    setSaid(null);
    setConfirm(false);
    try {
      if (kind === "remove") {
        await api.shared.remove(file.file_id);
        await load(query);
        setSaid({ ok: true, text: t("shared.removed") });
      } else {
        const out = kind === "names" ? await api.shared.withNames(file.file_id)
          : { ...await (kind === "original" ? api.shared.original(file.file_id) : api.shared.file(file.file_id)), unknown: 0 };
        if (await saveFile(out.name, out.blob)) {
          setSaid({ ok: out.unknown === 0, text: out.unknown ? t("shared.some", { name: out.name, n: out.unknown }) : t("shared.saved", { name: out.name }) });
        }
      }
    } catch (e) {
      if (e instanceof ApiError && e.code === "shared_not_found") await load(query);       // a colleague took it away meanwhile
      setSaid({ ok: false, text: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  };

  const rowKeys = (e: KeyboardEvent<HTMLTableRowElement>, at: number) => {
    const next = rovingIndex(e.key, at, items.length, { orientation: "vertical", wrap: false });
    if (next === null) return;
    e.preventDefault();
    setSelected(items[next].file_id);
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  };
  const type = (f: SharedFile) => t(`source.${f.source_type}` as Key);

  return (
    <div className="page full shared">
      <div className="titlebar">
        <h1>{t("shared.title")}</h1>
        <input type="search" value={query} maxLength={80} placeholder={t(found?.names === false ? "shared.search.file" : "shared.search")}
          aria-label={t(found?.names === false ? "shared.search.file" : "shared.search")} onChange={(e) => setQuery(e.target.value)} />
      </div>
      {said && <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>}
      <div className="split">
        <div className="tablewrap">
          {items.length > 0 && (
            <table className="data rows">
              <thead>
                <tr>
                  <th>{t(found?.names ? "shared.col.patient" : "shared.col.file")}</th><th>{t("history.col.source")}</th>
                  <th>{t("shared.col.by")}</th><th>{t("shared.col.when")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((f, i) => {
                  const line = patientsLine(f.patients);
                  return (
                    <tr key={f.file_id} className={current?.file_id === f.file_id ? "on" : ""} tabIndex={(current ? current === f : i === 0) ? 0 : -1}
                      onClick={() => { setSelected(f.file_id); setConfirm(false); }} onKeyDown={(e) => rowKeys(e, i)}>
                      <td><span className="with-icon"><FileIcon source={f.source_type} /><span>{line.shown ? <strong>{line.shown}</strong> : <span className={found?.names ? "muted" : ""}>{found?.names ? t("shared.nopatient") : f.name}</span>}
                        {line.more > 0 && <span className="muted"> {t("shared.more", { n: line.more })}</span>}</span></span></td>
                      <td>{type(f)}</td>
                      <td>{f.made_by ?? t("shared.gone")}</td>
                      <td>{when.format(new Date(f.made_at))}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          {found !== null && found.total > items.length && <p className="empty muted">{t("shared.first", { n: items.length, total: found.total })}</p>}
          {found === null && !said && <p className="loading empty" role="status"><Spinner />{t("history.loading")}</p>}
          {found !== null && items.length === 0 && (query.trim() ? (
            <div className="empty"><p>{t("shared.nomatch")}</p><button onClick={() => setQuery("")}>{t("shared.nomatch.clear")}</button></div>
          ) : (
            <div className="empty"><p className="muted">{t("shared.empty")}</p>
              {namesHere && onBringNames && <button onClick={onBringNames}>{t("shared.names.here")}</button>}</div>
          ))}
        </div>
        {current && (
          <aside className="details" aria-label={`${t("history.details")} ${current.name}`}>
            <p className="file">{current.name}</p>
            {current.patients.length > 1 && (
              <ul className="names">{current.patients.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
            <div className="column">
              {found?.names && current.original && (
                <button className="primary wide" disabled={busy !== null} aria-busy={busy === "original"} onClick={() => void work("original", current)}>
                  {busy === "original" && <Spinner />}{t("shared.original")}</button>
              )}
              {found?.names && (
                <button className={current.original ? "wide" : "primary wide"} disabled={busy !== null} aria-busy={busy === "names"}
                  onClick={() => void work("names", current)}>
                  {busy === "names" ? <><Spinner />{t("shared.names.working")}</> : t("shared.names")}</button>
              )}
              <button className="wide" disabled={busy !== null} onClick={() => void work("codes", current)}>{t("shared.codes")}</button>
            </div>
            {(current.mine || manages) && (confirm ? (
              <div className="column" role="alertdialog" aria-label={t("shared.remove")}>
                <p>{t("shared.remove.confirm")}</p>
                <div className="pair">
                  <button className="danger" autoFocus onClick={() => void work("remove", current)}>{t("shared.remove.yes")}</button>
                  <button onClick={() => setConfirm(false)}>{t("history.clear.no")}</button>
                </div>
              </div>
            ) : <button className="quiet" disabled={busy !== null} onClick={() => setConfirm(true)}>{t("shared.remove")}</button>)}
          </aside>
        )}
      </div>
    </div>
  );
}
