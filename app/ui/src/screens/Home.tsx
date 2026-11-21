import { useRef, useState, type DragEvent } from "react";

import { api, ApiError } from "../api.ts";
import { stateLabel } from "../labels.ts";
import type { Job } from "../types.ts";

export interface OpenFile {
  job: Job;
  fileName: string; // shown on this computer only, never sent anywhere else
  addedAt: Date;
}

const ACCEPT = ".txt,.md,.csv,.docx,.xlsx,.json,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

interface Props {
  files: OpenFile[];
  onOpened: (file: OpenFile) => void;
  onSelect: (jobId: string) => void;
}

/** R2.1: one drop zone and a file picker; files opened in this session below it. */
export function Home({ files, onOpened, onSelect }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = async (file: File | undefined) => {
    if (!file || busy) return;
    setBusy(true);
    setError(null);
    try {
      const job = await api.upload(file);
      onOpened({ job, fileName: file.name, addedAt: new Date() });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "This file could not be added. Please try again.");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void open(e.dataTransfer.files[0]);
  };

  return (
    <div className="page">
      <section className="hero">
        <div>
          <h1>Prepare a patient document for your AI assistant</h1>
          <p className="lede">
            ClinicSafeAI finds the 18 Safe Harbor identifiers, replaces them with codes, and lets you check every
            change before anything leaves this computer.
          </p>
          <ul className="promises">
            <li><Tick />Runs on this computer only, without the internet.</li>
            <li><Tick />Real names stay in an encrypted vault that opens with your PIN.</li>
            <li><Tick />You approve each file, and you can put the names back into the AI's answer.</li>
          </ul>
        </div>
        <div
          className={`drop${over ? " over" : ""}${busy ? " busy" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={drop}
        >
          <div className="lines" aria-hidden="true"><span /><span /><span /></div>
          {busy ? (
            <p className="big">Checking the file…</p>
          ) : (
            <>
              <p className="big">Drop a file here</p>
              <p className="muted">Text, Word, Excel, CSV, PDF (typed or scanned) or a picture (PNG, JPEG, TIFF)</p>
              <button className="primary" onClick={() => input.current?.click()}>Choose a file</button>
            </>
          )}
          <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => void open(e.target.files?.[0])} />
        </div>
      </section>
      {error && <div className="banner stop" role="alert">{error}</div>}

      {files.length > 0 && (
        <section className="recent">
          <h2>Open files</h2>
          <p className="muted small">Open files are kept only until ClinicSafeAI is closed.</p>
          <ul>
            {files.map((f) => (
              <li key={f.job.job_id}>
                <button className="item" onClick={() => onSelect(f.job.job_id)}>
                  <strong>{f.fileName}</strong>
                  <span className="chip">{f.job.source_type.toUpperCase()}</span>
                  <span className="muted small when">opened {f.addedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span>
                  <span className={`badge small ${f.job.state === "BLOCKED" ? "stop" : f.job.gate === "PASS" ? "ok" : "warn"}`}>
                    {stateLabel(f.job.state, f.job.gate)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>How a file goes through ClinicSafeAI</h2>
        <ol className="steps">
          <li><strong>Check</strong><p>Identifiers are highlighted on the left and replaced on the right. Anything unsure is yours to decide.</p></li>
          <li><strong>Approve</strong><p>You read the version to share and confirm nothing identifying is left.</p></li>
          <li><strong>Share</strong><p>Download or copy the coded version for an AI service your clinic has a BAA with.</p></li>
          <li><strong>Restore names</strong><p>Paste the AI's answer back; the codes turn into the real names, here only.</p></li>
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
