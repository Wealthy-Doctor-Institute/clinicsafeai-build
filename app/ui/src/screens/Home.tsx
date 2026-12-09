import { useRef, useState, type DragEvent } from "react";
import { Spinner } from "../components/Spinner.tsx";

import { api, ApiError } from "../api.ts";
import { useT } from "../i18n.ts";
import { stateKey } from "../labels.ts";
import type { Job } from "../types.ts";

export interface OpenFile {
  job: Job;
  fileName: string; // shown on this computer only, never sent anywhere else
  addedAt: Date;
  pasted?: boolean; // pasted text: its label is worded where it is shown, in that screen's language (QA-033)
}

const ACCEPT = ".txt,.md,.csv,.docx,.xlsx,.json,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

interface Props {
  files: OpenFile[];
  onOpened: (file: OpenFile) => void;
  onSelect: (jobId: string) => void;
}

/** R2.1: a file (drop zone or picker) or pasted text (contract 0.4.0, origin "paste"); both go
 * through the same check. Files opened in this session are listed below. */
export function Home({ files, onOpened, onSelect }: Props) {
  const { t } = useT();
  const input = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<"file" | "paste">("file");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");

  const send = async (file: File, origin: "file" | "paste", label: string) => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.upload(file, origin);
      onOpened({ job, fileName: label, addedAt: new Date(), pasted: origin === "paste" });
      if (origin === "paste") setText("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("new.error"));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  const open = (file: File | undefined) => {
    if (file && !busy) void send(file, "file", file.name);
  };

  const checkText = () => {
    if (!text.trim()) {
      setError(t("new.paste.empty"));
      return;
    }
    // Sent as a .txt file named "pasted.txt": the name is used for its extension only.
    void send(new File([text], "pasted.txt", { type: "text/plain" }), "paste", t("new.pasted"));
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
    open(e.dataTransfer.files[0]);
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
            <button role="tab" aria-selected={tab === "file"} className={tab === "file" ? "on" : ""}
              onClick={() => setTab("file")}>{t("new.tab.file")}</button>
            <button role="tab" aria-selected={tab === "paste"} className={tab === "paste" ? "on" : ""}
              onClick={() => setTab("paste")}>{t("new.tab.paste")}</button>
          </div>
          {tab === "file" ? (
            <div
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
                </>
              )}
              <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => open(e.target.files?.[0])} />
            </div>
          ) : (
            <div className="paste">
              <label htmlFor="paste-text"><strong>{t("new.paste.label")}</strong></label>
              <p className="muted small">{t("new.paste.help")}</p>
              <textarea id="paste-text" value={text} spellCheck={false} placeholder={t("new.paste.placeholder")}
                onChange={(e) => setText(e.target.value)} disabled={busy} />
              <div className="actions between">
                <span className="muted small">{t("new.paste.chars", { n: Array.from(text).length })}</span>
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

      {files.length > 0 && (
        <section className="recent">
          <h2>{t("new.open.title")}</h2>
          <p className="muted small">{t("new.open.note")}</p>
          <ul>
            {files.map((f) => (
              <li key={f.job.job_id}>
                <button className="item" onClick={() => onSelect(f.job.job_id)}>
                  <strong>{f.pasted ? t("new.pasted") : f.fileName}</strong>
                  <span className="chip">{f.job.source_type.toUpperCase()}</span>
                  <span className="muted small when">
                    {t("new.open.opened", { time: f.addedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) })}
                  </span>
                  <span className={`badge small ${f.job.state === "BLOCKED" ? "stop" : f.job.gate === "PASS" ? "ok" : "warn"}`}>
                    {t(stateKey(f.job.state, f.job.gate))}
                  </span>
                </button>
              </li>
            ))}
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
