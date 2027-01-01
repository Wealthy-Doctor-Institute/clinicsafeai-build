import { useEffect, useRef, useState, type DragEvent } from "react";

import { api, ApiError } from "../api.ts";
import { noAnswer, screensFor, useClinic } from "../clinic.ts";
import { FileIcon } from "../components/Icon.tsx";
import { LastFiles } from "../components/LastFiles.tsx";
import { Found } from "../components/Spectrum.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { Steps } from "../components/Steps.tsx";
import { type Key, useT } from "../i18n.ts";
import { MAX_FILES, takeFiles } from "../intake.ts";
import { familyCounts, stateKey } from "../labels.ts";
import type { HistoryRecord, Job } from "../types.ts";

export interface OpenFile {
  job: Job;
  fileName: string; // shown on this computer only, never sent anywhere else
  addedAt: Date;
  pasted?: boolean; // pasted text: its label is worded where it is shown, in that screen's language (QA-033)
  silent?: string; // its check was asked about and nothing answered: said until something does
  refused?: string; // checked in the background and not opened: the reason, in plain words (contract 0.8.0)
}

const KINDS = ["docx", "xlsx", "pdf", "txt", "image"];            // the kinds people know; the others open too
const LAST = 5;                                                  // files of the history shown below
const ACCEPT = ".txt,.md,.csv,.docx,.xlsx,.json,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

interface Props {
  files: OpenFile[];
  onOpened: (file: OpenFile, open: boolean) => void;
  onSelect: (jobId: string) => void;
  onDismiss: (jobId: string) => void;
  onRestore: () => void;
  onHistory: (taskId?: string) => void;
}

/** The history, newest first: numbers only. Read again when another file is ready. */
function useHistory(files: OpenFile[]): HistoryRecord[] {
  const [items, setItems] = useState<HistoryRecord[]>([]);
  const ready = files.filter((f) => f.job.state !== "PROCESSING" && !f.refused).length;
  useEffect(() => {
    let live = true;
    api.history.list().then((h) => { if (live) setItems(h.items); }, () => undefined);
    return () => { live = false; };
  }, [ready]);
  return items;
}

/** R2.1: a file (dropped anywhere on the screen, or chosen) or pasted text (contract 0.4.0, origin
 * "paste"): both go through the same check. Beside them, what happens next, in four steps (D-64); the
 * files of this session and the last ones before it are listed below. */
export function Home({ files, onOpened, onSelect, onDismiss, onRestore, onHistory }: Props) {
  const { t } = useT();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [added, setAdded] = useState(0);
  const [left, setLeft] = useState(0);          // files over the limit that were not added
  const [checking, setChecking] = useState<"file" | "paste">("file");   // what is on its way to the engine
  const clinic = useClinic();
  const screens = screensFor(clinic?.user.roles ?? null);       // nothing is offered here that this person's sign-in does not have
  const history = useHistory(files);
  const before = history.filter((r) => !files.some((f) => f.job.task_id === r.task_id)).slice(0, LAST);

  /** Every file is checked in the background, one after another (contract 0.8.0): one file opens
   * at once and shows its progress; several stay in the list below, each opened when ready. */
  const send = async (list: File[], origin: "file" | "paste", label?: string) => {
    setBusy(true);
    setChecking(origin);
    setErrors([]);
    setAdded(0);
    let count = 0;
    try {
      for (const file of list) {
        try {
          const job = await api.upload(file, origin, true);
          count += 1;
          onOpened({ job, fileName: label ?? file.name, addedAt: new Date(), pasted: origin === "paste" }, list.length === 1);
        } catch (e) {
          const why = e instanceof ApiError ? e.message : t("new.error");
          setErrors((all) => [...all, list.length > 1 ? `${file.name}: ${why}` : why]);
          if (e instanceof ApiError && (noAnswer(e.code) || e.code === "vault_locked")) break;   // no other file can be added now
        }
      }
      if (list.length > 1) setAdded(count);
      if (origin === "paste" && count) setText("");
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  const open = (list: FileList | null | undefined) => {
    if (busy) return;
    const { taken, left: rest } = takeFiles(list ? Array.from(list) : []);
    setLeft(rest);
    if (taken.length) void send(taken, "file");
  };

  const checkText = () => {
    if (!text.trim()) {
      setErrors([t("new.paste.empty")]);
      return;
    }
    // Sent as a .txt file named "pasted.txt": the name is used for its extension only.
    void send([new File([text], "pasted.txt", { type: "text/plain" })], "paste", t("new.pasted"));
  };

  const sample = async () => {
    try {
      setText((await api.testlab.sample("holdout")).text);
    } catch (e) {
      setErrors([e instanceof ApiError ? e.message : t("new.error")]);
    }
  };

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    open(e.dataTransfer.files);
  };

  const hold = (e: DragEvent) => {
    if (!e.dataTransfer.types.includes("Files")) return;         // words dragged inside the text box are not a file
    e.preventDefault();
    setOver(true);
  };
  return (
    <div className={`page intake${over ? " over" : ""}`} onDragOver={hold} onDrop={drop}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}>
      <header className="lead">
        <h1>{t("new.title")}</h1>
        <p>{t(clinic ? "new.lead.clinic" : "new.lead")}</p>
      </header>
      {(errors.length > 0 || left > 0 || added > 1) && (
        <div className="notes">
          {errors.length > 0 && <div className="banner stop" role="alert">{errors.map((e, n) => <p key={n}>{e}</p>)}</div>}
          {left > 0 && <p className="banner warn" role="status">{t("new.limit", { n: left, max: MAX_FILES })}</p>}
          {added > 1 && <p className="banner ok" role="status">{t("new.queue.added", { n: added })}</p>}
        </div>
      )}
      <div className="ways-in">
        <section className="drop" aria-label={t("new.tab.file")}>
          {busy && checking === "file" ? <p className="big" role="status"><Spinner />{t("new.checking")}</p> : (
            <>
              <p className="big">{t("new.drop")}</p>
              <button className="primary" disabled={busy} onClick={() => input.current?.click()}>{t("new.choose")}</button>
              <ul className="kinds">
                {KINDS.map((k) => <li key={k}><FileIcon source={k} />{t(`source.${k}` as Key)}</li>)}
              </ul>
            </>
          )}
          <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => open(e.target.files)} />
        </section>
        <section className="paste" aria-labelledby="paste-title">
          <h2 id="paste-title">{t("new.paste.or")}</h2>
          <textarea aria-label={t("new.paste.label")} value={text} rows={4} spellCheck={false} placeholder={t("new.paste.label")}
            onChange={(e) => setText(e.target.value)} disabled={busy} />
          <div className="actions">
            <button className={text.trim() ? "primary" : ""} disabled={busy || !text.trim()} onClick={checkText}>
              {busy && checking === "paste" ? <><Spinner />{t("new.checking")}</> : t("new.paste.check")}
            </button>
            {screens.includes("testlab") && <button className="quiet" disabled={busy} onClick={() => void sample()}>{t("new.paste.sample")}</button>}
          </div>
        </section>
      </div>
      <Steps onRestore={screens.includes("restore") ? onRestore : undefined} />
      {files.length > 0 && (
        <section className="panel open-now" aria-labelledby="open-title">
          <h2 id="open-title">{t("new.open.title")}</h2>
          <ul className="recent">
            {files.map((f) => <FileRow key={f.job.job_id} file={f} found={history.find((r) => r.task_id === f.job.task_id)} onOpen={onSelect} onRemove={onDismiss} />)}
          </ul>
        </section>
      )}
      {before.length > 0 && <LastFiles items={before} onHistory={onHistory} />}
    </div>
  );
}

/** One open file: its name, what was found in it, how it stands, and when it was added. A file that was
 * refused gives the reason instead and can only be removed. */
function FileRow({ file, found, onOpen, onRemove }: {
  file: OpenFile; found?: HistoryRecord; onOpen: (jobId: string) => void; onRemove: (jobId: string) => void;
}) {
  const { t, language } = useT();
  const { job, refused, silent } = file;
  const name = file.pasted ? t("new.pasted") : file.fileName;
  if (refused) {
    return (
      <li className="item refused">
        <FileIcon source={job.source_type} />
        <strong className="file">{name}</strong>
        <span className="why">{refused}</span>
        <button className="quiet" aria-label={`${t("new.queue.dismiss")}: ${name}`} onClick={() => onRemove(job.job_id)}>{t("new.queue.dismiss")}</button>
      </li>
    );
  }
  const { progress } = job;
  const share = progress?.total ? Math.round((progress.done / progress.total) * 100) : 0;
  const working = job.state === "PROCESSING";
  return (
    <li>
      <button className="item" onClick={() => onOpen(job.job_id)}>
        <FileIcon source={job.source_type} />
        <strong className="file">{name}</strong>
        {working
          ? <span className="badge busy">{progress?.queued ? t("new.queue.waiting") : progress?.total ? t("new.queue.checking", { n: share }) : t("new.queue.reading")}</span>
          : <span className={`badge ${job.state === "BLOCKED" ? "stop" : job.gate === "PASS" ? "ok" : "warn"}`}>{t(stateKey(job.state, job.gate))}</span>}
        <span className="found">
          {working && silent ? <span className="why">{silent}</span> : working ? <span className="bar"><span style={{ width: `${share}%` }} /></span> : found && <Found n={found.entities} counts={familyCounts(found.by_category)} />}
        </span>
        <time className="muted figures">{file.addedAt.toLocaleTimeString(language, { hour: "numeric", minute: "2-digit" })}</time>
      </button>
    </li>
  );
}
