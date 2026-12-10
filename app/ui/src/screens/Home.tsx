import { useId, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { Spinner } from "../components/Spinner.tsx";

import { api, ApiError } from "../api.ts";
import { useT } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";
import { stateKey } from "../labels.ts";
import type { Job } from "../types.ts";

export interface OpenFile {
  job: Job;
  fileName: string; // shown on this computer only, never sent anywhere else
  addedAt: Date;
  pasted?: boolean; // pasted text: its label is worded where it is shown, in that screen's language (QA-033)
  refused?: string; // checked in the background and not opened: the reason, in plain words (contract 0.8.0)
}

const ACCEPT = ".txt,.md,.csv,.docx,.xlsx,.json,.pdf,.png,.jpg,.jpeg,.tif,.tiff";
const TABS = ["file", "paste"] as const;

interface Props {
  files: OpenFile[];
  onOpened: (file: OpenFile, open: boolean) => void;
  onSelect: (jobId: string) => void;
  onDismiss: (jobId: string) => void;
}

/** R2.1: a file (drop zone or picker) or pasted text (contract 0.4.0, origin "paste"); both go
 * through the same check. Files opened in this session are listed below. */
export function Home({ files, onOpened, onSelect, onDismiss }: Props) {
  const { t } = useT();
  const input = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<"file" | "paste">("file");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [added, setAdded] = useState(0);
  const ids = useId();

  // The two tabs are one stop for Tab; Left and Right (and Home, End) move between them (WAI-ARIA tabs).
  const tabKeys = (e: KeyboardEvent<HTMLButtonElement>) => {
    const next = rovingIndex(e.key, TABS.indexOf(tab), TABS.length, { orientation: "horizontal" });
    if (next === null) return;
    e.preventDefault();
    setTab(TABS[next]);
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
  };

  /** Every file is checked in the background, one after another (contract 0.8.0): one file opens
   * at once and shows its progress; several stay in the list below, each opened when ready. */
  const send = async (list: File[], origin: "file" | "paste", label?: string) => {
    setBusy(true);
    setError(null);
    setAdded(0);
    try {
      for (const file of list) {
        try {
          const job = await api.upload(file, origin, true);
          onOpened({ job, fileName: label ?? file.name, addedAt: new Date(), pasted: origin === "paste" }, list.length === 1);
        } catch (e) {
          setError(e instanceof ApiError ? `${list.length > 1 ? `${file.name}: ` : ""}${e.message}` : t("new.error"));
          if (list.length === 1) return;
        }
      }
      if (list.length > 1) setAdded(list.length);
      if (origin === "paste") setText("");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  const open = (list: FileList | null | undefined) => {
    const chosen = list ? Array.from(list).slice(0, 50) : [];
    if (chosen.length && !busy) void send(chosen, "file");
  };

  const checkText = () => {
    if (!text.trim()) {
      setError(t("new.paste.empty"));
      return;
    }
    // Sent as a .txt file named "pasted.txt": the name is used for its extension only.
    void send([new File([text], "pasted.txt", { type: "text/plain" })], "paste", t("new.pasted"));
  };

  const sample = async () => {
    try {
      setText((await api.testlab.sample("holdout")).text);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("new.error"));
    }
  };

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    open(e.dataTransfer.files);
  };

  return (
    <div className="page">
      <section className="hero">
        <div>
          <h1>{t("new.title")}</h1>
          <p className="lede">{t("new.lede")}</p>
          <ul className="promises">
            <li><Tick />{t("new.promise1")}</li>
            <li><Tick />{t("new.promise2")}</li>
            <li><Tick />{t("new.promise3")}</li>
          </ul>
          <p className="muted small">{t("new.blocks")}</p>
        </div>
        <div className="intake">
          <div className="tabs" role="tablist">
            {TABS.map((name) => (
              <button key={name} role="tab" id={`${ids}-tab-${name}`} aria-selected={tab === name} aria-controls={`${ids}-panel`}
                tabIndex={tab === name ? 0 : -1} className={tab === name ? "on" : ""}
                onKeyDown={tabKeys} onClick={() => setTab(name)}>{t(name === "file" ? "new.tab.file" : "new.tab.paste")}</button>
            ))}
          </div>
          {tab === "file" ? (
            <div
              role="tabpanel" id={`${ids}-panel`} aria-labelledby={`${ids}-tab-file`}
              className={`drop${over ? " over" : ""}${busy ? " busy" : ""}`}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={() => setOver(false)}
              onDrop={drop}
            >
              <div className="lines" aria-hidden="true"><span /><span /><span /></div>
              {busy ? (
                <>
                  <p className="big" role="status"><Spinner />{t("new.checking")}</p>
                  <p className="muted">{t("new.checking.hint")}</p>
                </>
              ) : (
                <>
                  <p className="big">{t("new.drop")}</p>
                  <p className="muted">{t("new.types")}</p>
                  <button className="primary" onClick={() => input.current?.click()}>{t("new.choose")}</button>
                  <p className="muted small">{t("new.drop.many")}</p>
                </>
              )}
              <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => open(e.target.files)} />
            </div>
          ) : (
            <div className="paste" role="tabpanel" id={`${ids}-panel`} aria-labelledby={`${ids}-tab-paste`}>
              <label htmlFor="paste-text"><strong>{t("new.paste.label")}</strong></label>
              <p className="muted small">{t("new.paste.help")}</p>
              <textarea id="paste-text" value={text} spellCheck={false} placeholder={t("new.paste.placeholder")}
                onChange={(e) => setText(e.target.value)} disabled={busy} />
              <div className="actions between">
                <span className="muted small figures">{t("new.paste.chars", { n: Array.from(text).length })}</span>
                <span className="actions tight">
                  <button className="link" disabled={busy} onClick={() => void sample()}>{t("new.paste.sample")}</button>
                  <button className="primary" disabled={busy || !text.trim()} onClick={checkText}>
                    {busy ? <><Spinner />{t("new.checking")}</> : t("new.paste.check")}
                  </button>
                </span>
              </div>
            </div>
          )}
        </div>
      </section>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {added > 1 && <div className="banner ok" role="status">{t("new.queue.added", { n: added })}</div>}

      {files.length > 0 && (
        <section className="recent">
          <h2>{t("new.open.title")}</h2>
          <p className="muted small">{t("new.open.note")}</p>
          <ul>
            {files.map((f) => {
              const progress = f.job.progress;
              const share = progress?.total ? Math.round((progress.done / progress.total) * 100) : 0;
              return (
                <li key={f.job.job_id} className={f.refused ? "refused" : ""}>
                  <button className="item" onClick={() => (f.refused ? onDismiss(f.job.job_id) : onSelect(f.job.job_id))}
                    aria-label={f.refused ? `${f.fileName}: ${t("new.queue.dismiss")}` : undefined}>
                    <strong>{f.pasted ? t("new.pasted") : f.fileName}</strong>
                    <span className="chip">{f.job.source_type.toUpperCase()}</span>
                    <span className="muted small when">
                      {f.refused ?? t("new.open.opened", { time: f.addedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) })}
                    </span>
                    {f.refused ? (
                      <span className="badge small stop">{t("new.queue.refused")}</span>
                    ) : f.job.state === "PROCESSING" ? (
                      <span className="badge small busy">
                        <span className="minibar" aria-hidden="true"><span style={{ width: `${share}%` }} /></span>
                        {progress?.queued ? t("new.queue.waiting") : progress?.total ? t("new.queue.checking", { n: share }) : t("new.queue.reading")}
                      </span>
                    ) : (
                      <span className={`badge small ${f.job.state === "BLOCKED" ? "stop" : f.job.gate === "PASS" ? "ok" : "warn"}`}>
                        {t(stateKey(f.job.state, f.job.gate))}
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <section>
        <h2>{t("new.how")}</h2>
        <ol className="steps">
          <li><strong>{t("new.step1")}</strong><p>{t("new.step1.body")}</p></li>
          <li><strong>{t("new.step2")}</strong><p>{t("new.step2.body")}</p></li>
          <li><strong>{t("new.step3")}</strong><p>{t("new.step3.body")}</p></li>
          <li><strong>{t("new.step4")}</strong><p>{t("new.step4.body")}</p></li>
        </ol>
      </section>
    </div>
  );
}

function Tick() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="7.25" fill="var(--pine-soft)" />
      <path d="M4.8 8.3 7 10.4l4.3-4.6" fill="none" stroke="var(--pine)" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
