import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api.ts";
import { Segments } from "../components/Icon.tsx";
import { categoryName, useT } from "../i18n.ts";
import type { TestLabRun } from "../types.ts";

const SAMPLES = 9;
const pct = (x: number) => `${(100 * x).toFixed(1)}%`;

/** Test lab (contract 0.4.0, D-37): the shipped detectors on synthetic notes with known answers. */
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

  // Before the first run, a few of the invented notes show what the test reads.
  const [samples, setSamples] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    void Promise.all(Array.from({ length: SAMPLES }, () => api.testlab.sample(corpus).then((s) => s.text, () => "")))
      .then((texts) => { if (live) setSamples([...new Set(texts)].filter(Boolean)); });
    return () => { live = false; };
  }, [corpus]);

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
    <div className="page full lab">
      <div className="titlebar">
        <h1>{t("lab.title")}</h1>
        <Segments label={t("lab.set")} value={corpus} disabled={running} onChoose={setCorpus} choices={[
          { value: "holdout", name: t("lab.set.holdout"), title: t("lab.set.holdout.body") },
          { value: "original", name: t("lab.set.original"), title: t("lab.set.original.body") }]} />
        <select aria-label={t("lab.count")} value={notes} onChange={(e) => setNotes(Number(e.target.value))} disabled={running}>
          {[8, 16, 24, 40].map((n) => <option key={n} value={n}>{t("lab.notes", { n })}</option>)}
        </select>
        <button className="primary" disabled={running} onClick={() => void start()}>{t("lab.run")}</button>
      </div>
      <p className="muted">{t("lab.note")}</p>
      {error && <p className="banner stop" role="alert">{error}</p>}
      {run?.state === "failed" && <p className="banner stop" role="alert">{t("lab.failed")}</p>}

      {running && run && (
        <div className="running" role="status">
          <div className="bar"><span style={{ width: `${(100 * run.done) / run.notes}%` }} /></div>
          <p>{t("lab.running", { done: Math.min(run.done + 1, run.notes), total: run.notes })}</p>
        </div>
      )}

      {!result && samples.length > 0 && (
        <ul className="lab-notes" aria-label={t("lab.sample")}>
          {samples.map((text) => <li key={text}><pre>{text}</pre></li>)}
        </ul>
      )}

      {result && (
        <>
          <section className="results">
            <p className="headline"><b>{pct(result.strict_recall)}</b>{t("lab.recall")}</p>
            <dl>
              <Fact label={t("lab.found")} value={String(result.identifiers)} />
              <Fact label={t("lab.replaced")} value={String(result.replaced)} />
              <Fact label={t("lab.held")} value={String(result.held_for_review)} />
              <Fact label={t("lab.missed")} value={String(result.missed)} warn={result.missed > 0} />
              <Fact label={t("lab.precision")} value={pct(result.char_precision)} />
              <Fact label={t("lab.speed")} value={`${(result.ms_per_note / 1000).toFixed(1)} s`} />
            </dl>
          </section>
          <div className="split">
            <div className="tablewrap">
              <table className="data">
                <thead>
                  <tr><th>{t("lab.by")}</th><th className="num">{t("lab.found")}</th><th className="num">{t("lab.replaced")}</th>
                    <th className="num">{t("lab.held")}</th><th className="num">{t("lab.missed")}</th></tr>
                </thead>
                <tbody>
                  {Object.entries(result.by_category).map(([c, row]) => (
                    <tr key={c}>
                      <td>{categoryName(c, language)}</td><td className="num">{row.identifiers}</td>
                      <td className="num">{row.replaced}</td><td className="num">{row.held}</td>
                      <td className={`num${row.missed ? " missed" : ""}`}>{row.missed}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <section className="details">
              <h2>{t("lab.misses")}</h2>
              {result.missed_examples.length === 0 ? <p className="muted">{t("lab.nomiss")}</p> : (
                <ul className="misses">
                  {result.missed_examples.map((m, i) => (
                    <li key={i}><strong className="quote">{m.value}</strong><span className="kind">{categoryName(m.category, language)}</span>
                      <p className="muted">…{m.context}…</p></li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

function Fact({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return <div className={warn ? "missed" : ""}><dt>{label}</dt><dd>{value}</dd></div>;
}
