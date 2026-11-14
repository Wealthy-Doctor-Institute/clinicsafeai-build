import { useRef, useState, type DragEvent } from "react";

import { api, ApiError } from "../api.ts";
import { stateLabel } from "../labels.ts";
import type { Job } from "../types.ts";

export interface OpenFile {
  job: Job;
  fileName: string; // shown on this computer only, never sent anywhere else
  addedAt: Date;
}

const ACCEPT = ".txt,.csv,.docx,.pdf";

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
      <div
        className={`drop${over ? " over" : ""}${busy ? " busy" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        {busy ? (
          <p className="big">Checking the file…</p>
        ) : (
          <>
            <p className="big">Drop a file here</p>
            <p className="muted">Text, Word, CSV or PDF (with selectable text)</p>
            <button className="primary" onClick={() => input.current?.click()}>Choose a file</button>
          </>
        )}
        <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => void open(e.target.files?.[0])} />
      </div>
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
                  <span className="muted"> · {f.job.source_type.toUpperCase()} · {f.addedAt.toLocaleTimeString()}</span>
                  <span className={`badge small ${f.job.state === "BLOCKED" ? "stop" : f.job.gate === "PASS" ? "ok" : "warn"}`}>
                    {stateLabel(f.job.state, f.job.gate)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
