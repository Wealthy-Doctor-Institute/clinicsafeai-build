import { useEffect, useMemo, useState, type ReactNode } from "react";

import { barsOf, figuresOf, inRange, ticksOf, typesOf, type Bar, type Range } from "../activity.ts";
import { api, ApiError } from "../api.ts";
import { Icon, Segments } from "../components/Icon.tsx";
import { LastFiles } from "../components/LastFiles.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { categoryName, useT, type Key } from "../i18n.ts";
import { IDLE_LOCK_MINUTES } from "../interaction.ts";
import { family } from "../labels.ts";
import { remember, remembered } from "../remember.ts";
import type { Health, HistoryAnswer, HistoryRecord, VaultStatus } from "../types.ts";
import type { OpenFile } from "./Home.tsx";

const LAST = 6;
const TYPES = 8;

interface Props {
  files: OpenFile[];
  health: Health | null;
  vault: VaultStatus;
  onFile: (jobId: string) => void;
  onHistory: (taskId?: string) => void;
  onNewFile: () => void;
}

/**
 * The work on this computer at a glance (D-64): how many files, what was hidden, what is left to do, and
 * whether everything that protects the names is in place.
 *
 * Every figure comes from the history, which holds counts and dates only, or from the engine's own
 * status: nothing is estimated, and what was not confirmed is said to be so.
 */
export function Dashboard({ files, health, vault, onFile, onHistory, onNewFile }: Props) {
  const { t } = useT();
  const [history, setHistory] = useState<HistoryAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [range, setRange] = useState<Range>(() => (remembered<string>("range", "30") === "7" ? 7 : 30));
  const ready = files.filter((f) => f.job.state !== "PROCESSING").length;        // read again when a file is done
  useEffect(() => {
    let live = true;
    api.history.list().then((h) => { if (live) { setHistory(h); setError(null); } },
      (e: unknown) => { if (live) setError(e instanceof ApiError ? e.message : String(e)); });
    return () => { live = false; };
  }, [ready]);
  const choose = (value: string) => {
    setRange(value === "all" ? "all" : value === "7" ? 7 : 30);
    remember("range", value);
  };
  const ranges: { value: string; name: string }[] = [{ value: "7", name: t("dash.days", { n: 7 }) }, { value: "30", name: t("dash.days", { n: 30 }) }];
  if ((history?.retention_days ?? 0) > 30) ranges.push({ value: "all", name: t("dash.all") });

  return (
    <div className="page dashboard">
      <div className="titlebar">
        <h1>{t("nav.dashboard")}</h1>
        {history && history.items.length > 0 && <Segments label={t("dash.range")} value={String(range)} choices={ranges} onChoose={choose} />}
      </div>
      {error && <p className="banner stop" role="alert">{error}</p>}
      {!history && !error && <p className="loading" role="status"><Spinner />{t("history.loading")}</p>}
      {history && history.items.length === 0 && (
        <section className="panel start-here">
          <p>{t("dash.empty")}</p>
          <button className="primary" onClick={onNewFile}><Icon name="plus" />{t("new.tab.file")}</button>
        </section>
      )}
      {history && history.items.length > 0 && <Work history={history} range={range} files={files} onFile={onFile} onHistory={onHistory} />}
      <Protection health={health} vault={vault} />
    </div>
  );
}

function Work({ history, range, files, onFile, onHistory }: {
  history: HistoryAnswer; range: Range; files: OpenFile[]; onFile: (jobId: string) => void; onHistory: (taskId?: string) => void;
}) {
  const { t, language } = useT();
  const now = useMemo(() => new Date(), [history]);              // the figures and the bars end at the same moment
  const sums = figuresOf(history.items, history.restored, now, range);
  const types = typesOf(inRange(history.items, now, range), TYPES);
  const n = (value: number) => value.toLocaleString(language);
  const most = types.top[0]?.[1] ?? 1;
  const tiles: { label: Key; value: number; more: string }[] = [
    { label: "dash.files", value: sums.files, more: t("dash.files.more", { n: n(sums.downloaded) }) },
    { label: "dash.hidden", value: sums.hidden, more: t("dash.hidden.more", { n: n(sums.files ? Math.round(sums.hidden / sums.files) : 0) }) },
    { label: "dash.decided", value: sums.hiddenByYou + sums.shownByYou, more: t("dash.decided.more", { hidden: n(sums.hiddenByYou), shown: n(sums.shownByYou) }) },
    { label: "dash.answers", value: sums.answers, more: t("dash.answers.more", { n: n(sums.codes) }) },
  ];
  return (
    <>
      <dl className="panel figures-row">
        {tiles.map((tile) => (
          <div key={tile.label}><dt>{t(tile.label)}</dt><dd><b>{n(tile.value)}</b><span className="muted">{tile.more}</span></dd></div>
        ))}
      </dl>
      <section className="panel daily" aria-labelledby="dash-days">
        <h2 id="dash-days">{t("dash.activity")}</h2>
        <Days records={history.items} now={now} range={range} />
      </section>
      <section className="panel types" aria-labelledby="dash-types">
        <h2 id="dash-types">{t("dash.types")}</h2>
        {types.top.length === 0 ? <p className="muted">{t("dash.nothing")}</p> : (
          <ul className="type-bars">
            {types.top.map(([c, count]) => (
              <li key={c}>
                <span>{categoryName(c, language)}</span>
                <span className="track"><span className={`f-${family(c)}`} style={{ width: `${(100 * count) / most}%` }} /></span>
                <b className="figures">{n(count)}</b>
              </li>
            ))}
            {types.rest > 0 && <li className="muted"><span>{t("dash.types.rest")}</span><b className="figures">{n(types.rest)}</b></li>}
          </ul>
        )}
      </section>
      <LastFiles items={history.items.slice(0, LAST)} files={files} onFile={onFile} onHistory={onHistory} />
    </>
  );
}

/** Files by day: the whole bar is what was checked, its dark part what was also downloaded. */
function Days({ records, now, range }: { records: HistoryRecord[]; now: Date; range: Range }) {
  const { t, language } = useT();
  const { step, bars } = useMemo(() => barsOf(records, now, range), [records, now, range]);
  const [at, setAt] = useState<number | null>(null);
  const day = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric" }), [language]);
  const named = (b: Bar) => (step === "day" ? day.format(b.from) : day.formatRange(b.from, b.to));
  const ticks = ticksOf(Math.max(...bars.map((b) => b.files)));
  const top = ticks[ticks.length - 1];
  // As many dates as have room: the first, the last, and evenly between them.
  const every = Math.max(1, Math.ceil(bars.length / 7));
  const dated = (i: number) => (bars.length - 1 - i) % every === 0;
  const shown = at === null ? null : bars[at];
  return (
    <figure className="chart">
      <figcaption className="legend"><span><i className="downloaded" />{t("dash.downloaded")}</span><span><i className="only-checked" />{t("dash.only-checked")}</span></figcaption>
      <div className="plot" aria-hidden="true" onPointerLeave={() => setAt(null)}>
        {ticks.map((tick) => <span key={tick} className="tick figures" style={{ bottom: `${(100 * tick) / top}%` }}><span>{tick.toLocaleString(language)}</span></span>)}
        <ol>
          {bars.map((b, i) => (
            <li key={b.from.getTime()} className={at === i ? "on" : ""} onPointerEnter={() => setAt(i)}>
              <span className="stack" style={{ height: `${(100 * b.files) / top}%` }}>
                {b.files > b.downloaded && <span className="only-checked" style={{ flexGrow: b.files - b.downloaded }} />}
                {b.downloaded > 0 && <span className="downloaded" style={{ flexGrow: b.downloaded }} />}
              </span>
              {dated(i) && <span className="date figures">{day.format(b.to)}</span>}
            </li>
          ))}
        </ol>
        {shown && at !== null && (
          <dl className={`tip${at > bars.length / 2 ? " left" : ""}`} style={{ [at > bars.length / 2 ? "right" : "left"]: `${(100 * (at > bars.length / 2 ? bars.length - at : at + 1)) / bars.length}%` }}>
            <div className="when">{named(shown)}</div>
            <div><dt>{t("dash.files")}</dt><dd>{shown.files}</dd></div>
            <div><dt>{t("dash.downloaded")}</dt><dd>{shown.downloaded}</dd></div>
            <div><dt>{t("dash.hidden")}</dt><dd>{shown.hidden.toLocaleString(language)}</dd></div>
          </dl>
        )}
      </div>
      <table className="sr">
        <caption>{t("dash.activity")}</caption>
        <thead><tr><th>{t("history.col.created")}</th><th>{t("dash.files")}</th><th>{t("dash.downloaded")}</th><th>{t("dash.hidden")}</th></tr></thead>
        <tbody>{bars.filter((b) => b.files > 0).map((b) => <tr key={b.from.getTime()}><th>{named(b)}</th><td>{b.files}</td><td>{b.downloaded}</td><td>{b.hidden}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}

/** What protects the names, each with how it stands now. What was not confirmed is never shown as in place. */
function Protection({ health, vault }: { health: Health | null; vault: VaultStatus }) {
  const { t } = useT();
  const models = health?.models_loading ? "wait" : health?.models_verified ? "ok" : "warn";
  const lines: { label: Key; tone: "ok" | "warn" | "wait"; how: ReactNode }[] = [
    { label: "guard.drive", tone: health?.drive_encrypted ? "ok" : "warn", how: t(health?.drive_encrypted ? "guard.on" : "guard.drive.unknown") },
    { label: "guard.names", tone: "ok", how: t("guard.names.how") },
    { label: "guard.models", tone: models, how: t(models === "ok" ? "guard.models.ok" : models === "wait" ? "nav.starting" : "nav.testmode", { v: health?.engine_version ?? "" }) },
    { label: "guard.internet", tone: "ok", how: t("guard.internet.how") },
    { label: "guard.lock", tone: "ok", how: t("guard.lock.how", { n: IDLE_LOCK_MINUTES }) },
    ...(vault.retention_days ? [{ label: "guard.keep" as Key, tone: "ok" as const, how: t("guard.keep.how", { n: vault.retention_days }) }] : []),
    { label: "guard.pictures", tone: health?.text_recognition ? "ok" : "warn", how: t(health?.text_recognition ? "guard.pictures.how" : "guard.pictures.none") },
  ];
  return (
    <section className="panel guard" aria-labelledby="dash-guard">
      <h2 id="dash-guard">{t("guard.title")}</h2>
      <ul>
        {lines.map((l) => (
          <li key={l.label} className={l.tone}>
            {l.tone === "wait" ? <Spinner /> : <Icon name={l.tone === "ok" ? "check" : "question"} />}
            <span>{t(l.label)}</span><span className="how">{l.how}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
