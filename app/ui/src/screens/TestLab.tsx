import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api.ts";
import { categoryName, useT } from "../i18n.ts";
import type { TestLabRun } from "../types.ts";

const pct = (x: number) => `${(100 * x).toFixed(1)}%`;

/** Test lab (contract 0.4.0, D-29): the shipped detectors on synthetic notes with known answers. */
export function TestLab() {
  const { t, language } = useT();
  const [corpus, setCorpus] = useState<"holdout" | "original">("holdout");
  const [notes, setNotes] = useState(16);
  const [run, setRun] = useState<TestLabRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);

  const poll = (id: string) => {
    timer.current = window.setTimeout(async () => {
      try {
        const next = await api.testlab.get(id);
        setRun(next);
        if (next.state === "running") poll(id);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : String(e));
      }
    }, 500);
  };

  const start = async () => {
    setError(null);
    try {
      const started = await api.testlab.start(corpus, notes);
      setRun(started);
      poll(started.run_id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const running = run?.state === "running";
  const result = run?.state === "done" ? run.result : null;

  return (
    <div className="page wide">
      <h1>{t("lab.title")}</h1>
      <p className="muted">{t("lab.lede")}</p>
      {error && <div className="banner stop" role="alert">{error}</div>}

      <section className="card lab-controls">
        <fieldset>
          <legend>{t("lab.set")}</legend>
          <label className="check"><input type="radio" name="corpus" checked={corpus === "holdout"}
            onChange={() => setCorpus("holdout")} disabled={running} />{t("lab.set.holdout")}</label>
          <label className="check"><input type="radio" name="corpus" checked={corpus === "original"}
            onChange={() => setCorpus("original")} disabled={running} />{t("lab.set.original")}</label>
        </fieldset>
        <label>
          {t("lab.count")}
          <select value={notes} onChange={(e) => setNotes(Number(e.target.value))} disabled={running}>
            {[8, 16, 24, 40].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button className="primary" disabled={running} onClick={() => void start()}>{t("lab.run")}</button>
      </section>

      {running && run && (
        <div className="progress" role="status">
          <div className="bar"><span style={{ width: `${(100 * run.done) / run.notes}%` }} /></div>
          <p className="muted small">{t("lab.running", { done: Math.min(run.done + 1, run.notes), total: run.notes })}</p>
        </div>
      )}
      {run?.state === "failed" && <div className="banner stop">{t("lab.failed")}</div>}

      {result && (
        <>
          <section className="tiles">
            <Tile label={t("lab.recall")} value={pct(result.strict_recall)} strong />
            <Tile label={t("lab.found")} value={String(result.identifiers)} />
            <Tile label={t("lab.replaced")} value={String(result.replaced)} />
            <Tile label={t("lab.held")} value={String(result.held_for_review)} />
            <Tile label={t("lab.missed")} value={String(result.missed)} warn={result.missed > 0} />
            <Tile label={t("lab.precision")} value={pct(result.char_precision)} />
            <Tile label={t("lab.speed")} value={`${(result.ms_per_note / 1000).toFixed(1)} s`} />
          </section>
          <div className="split">
            <section className="card">
              <h3>{t("lab.by")}</h3>
              <table className="data">
                <thead>
                  <tr><th /><th className="num">{t("lab.found")}</th><th className="num">{t("lab.replaced")}</th>
                    <th className="num">{t("lab.held")}</th><th className="num">{t("lab.missed")}</th></tr>
                </thead>
                <tbody>
                  {Object.entries(result.by_category).map(([c, row]) => (
                    <tr key={c}>
                      <td>{categoryName(c, language)}</td><td className="num">{row.identifiers}</td>
                      <td className="num">{row.replaced}</td><td className="num">{row.held}</td>
                      <td className={`num${row.missed ? " warn-text" : ""}`}>{row.missed}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            <section className="card">
              <h3>{t("lab.misses")}</h3>
              {result.missed_examples.length === 0 ? <p className="muted">{t("lab.nomiss")}</p> : (
                <ul className="misses">
                  {result.missed_examples.map((m, i) => (
                    <li key={i}><span className="chip">{categoryName(m.category, language)}</span> <mark>{m.value}</mark>
                      <p className="muted small">…{m.context}…</p></li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
      <p className="muted small">{t("lab.note")}</p>
    </div>
  );
}

function Tile({ label, value, strong, warn }: { label: string; value: string; strong?: boolean; warn?: boolean }) {
  return (
    <div className={`tile${strong ? " strong" : ""}${warn ? " warn" : ""}`}>
      <span className="value">{value}</span>
      <span className="label">{label}</span>
    </div>
  );
}
