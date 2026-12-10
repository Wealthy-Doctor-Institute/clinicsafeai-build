import { useEffect, useRef, useState } from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { copyText } from "../clipboard.ts";
import { FilePick } from "../components/FilePick.tsx";
import { Spinner, Working } from "../components/Spinner.tsx";
import { useDelayed, useFocusReturn } from "../hooks.ts";
import type { RestoreResult, RestoredFile } from "../types.ts";

/** After restoring: the result's Copy button, or the PIN field when there is nothing to copy. */
const AFTER_RESTORE = () => document.querySelector("[data-focus='restored']") ?? document.querySelector("[data-focus='pin']");

const FILE_TYPES = ".txt,.md,.csv,.json,.docx,.xlsx,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

/** R7.2, R7.3: paste the AI answer, or give its file, enter the PIN, and get the real names back.
 * A file comes back as the same type of file (contract 0.4.0). Nothing here is stored. */
export function Restore() {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [saved, setSaved] = useState<Omit<RestoredFile, "blob"> | null>(null);
  const [pin, setPin] = useState("");
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [working, setWorking] = useState<"names" | "file" | null>(null);
  const busy = working !== null;
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // One restore at a time: Enter pressed twice must not send the PIN twice (each wrong PIN counts
  // towards the five-try wait), and an older answer must never arrive over a newer one.
  const inFlight = useRef(false);
  const focusAfter = useFocusReturn(busy);
  const slow = useDelayed(busy);

  useEffect(() => () => { setText(""); setResult(null); setFile(null); }, []);

  const restoreFile = async () => {
    if (!file || inFlight.current) return;
    inFlight.current = true;
    focusAfter(() => document.querySelector("[data-focus='pin']"));
    setWorking("file");
    setError(null);
    setSaved(null);
    try {
      const out = await api.restoreFile(file, pin);
      if (await saveFile(out.name, out.blob)) {    // saved where the physician chooses
        setSaved({ name: out.name, restored: out.restored, unknown: out.unknown });
      } else {
        setError("Not saved: the save window was closed. Press the button again to save the file.");
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Names could not be restored in this file. Please try again.");
    } finally {
      inFlight.current = false;
      setPin("");
      setWorking(null);
    }
  };

  const restore = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    focusAfter(AFTER_RESTORE);
    setWorking("names");
    setError(null);
    setCopied(false);
    try {
      setResult(await api.restore(text, pin));
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "Names could not be restored. Please try again.");
    } finally {
      inFlight.current = false;
      setPin("");
      setWorking(null);
    }
  };

  // QA-022: what was not restored is either a whole code this computer does not have, or a piece
  // that looks like a code but lost a bracket or a character. The two are said apart.
  const whole = (piece: string) => /^\[\s*[A-Za-z_]+\s*-\s*[0-9A-Za-z]{6}\s*\]$/.test(piece);
  const unknownCodes = (result?.unknown_tokens ?? []).filter(whole);
  const damaged = (result?.unknown_tokens ?? []).filter((piece) => !whole(piece));

  const clear = () => {
    setText("");
    setPin("");                 // QA-025: Clear empties every field, the PIN included
    setFile(null);
    setSaved(null);
    setResult(null);
    setError(null);
    setCopied(false);
  };

  return (
    <div className="page restore">
      <h1>Restore names</h1>
      <p className="muted">
        Paste the AI answer, or choose the file it gave you. Codes such as [PATIENT-7K3Q9F] are replaced with the real
        details stored on this computer.
      </p>
      <label className="block">
        AI answer
        <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} disabled={busy} />
      </label>
      <div className="block">
        <span className="field-label">Or a file</span>
        <FilePick accept={FILE_TYPES} file={file} disabled={busy}
          onFile={(f) => { setFile(f); setSaved(null); setError(null); }}
          hint="Text, Word, Excel, CSV, PDF or a picture. You get the same type of file back. In a PDF or a picture the details are written over the codes, and its pages come back as pictures." />
      </div>
      <div className="actions">
        <label>
          PIN
          <input type="password" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)} data-focus="pin"
                 onKeyDown={(e) => e.key === "Enter" && !e.repeat && !busy && pin && (text ? void restore() : file && void restoreFile())} />
        </label>
        <button className="primary" disabled={busy || !text.trim() || !pin} aria-busy={working === "names"} onClick={restore}>
          {working === "names" ? <><Spinner />Restoring…</> : "Restore names"}
        </button>
        <button className="primary" disabled={busy || !file || !pin} aria-busy={working === "file"} onClick={restoreFile}>
          {working === "file" ? <><Spinner />Restoring the file…</> : "Restore file"}
        </button>
        <button disabled={busy || (!text && !pin && !file && !result && !saved && !error)} onClick={clear}>Clear</button>
      </div>
      {!busy && !pin && (text.trim() || file) && <p className="muted small">Enter your PIN to restore the names.</p>}
      {slow && working === "file" && (
        <Working>Reading the file and writing the real details back. A PDF or a picture can take up to a minute.</Working>
      )}
      {slow && working === "names" && <Working>Putting the real details back…</Working>}
      {error && <div className="banner stop" role="alert">{error}</div>}
      {saved && (
        <section className="card" aria-live="polite">
          <h3>File with real details saved</h3>
          <p>
            {saved.name}: {saved.restored === 1 ? "1 code replaced." : `${saved.restored} codes replaced.`}
            {saved.unknown > 0 && ` ${saved.unknown === 1 ? "1 code was" : `${saved.unknown} codes were`} not restored and ${saved.unknown === 1 ? "stays as it is" : "stay as they are"}: not made on this computer, not complete, or not read clearly.`}
          </p>
          <p className="muted small">
            This file holds real patient details. Keep it on this computer or in the clinic's records system, and do not
            send it to an AI service.
          </p>
        </section>
      )}
      {result && (
        <section className="card">
          <h3>Answer with real details</h3>
          <p className="muted">
            {result.restored === 1 ? "1 code replaced." : `${result.restored} codes replaced.`}
          </p>
          {unknownCodes.length > 0 && (
            <p className="banner warn" role="status">Not found on this computer: {unknownCodes.join(", ")}.</p>
          )}
          {damaged.length > 0 && (
            <p className="banner warn" role="status">
              {damaged.length === 1 ? "This looks like a code but is incomplete, so it was" : "These look like codes but are incomplete, so they were"} left
              as written: {damaged.join(", ")}. Check whether a bracket or a character was lost on the way.
            </p>
          )}
          <pre className="result" aria-live="polite">{result.text}</pre>
          <div className="actions">
            <button data-focus="restored" onClick={async () => {
              if (await copyText(result.text)) setCopied(true);
              else setError("Copying is not available here. Select the text above and copy it yourself.");
            }}>Copy</button>
            {copied && (
              <span className="muted small">
                Copied with real patient details. Windows clipboard history (Win + V) and cloud clipboard sync keep
                copies: clear them when you are done.
              </span>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
