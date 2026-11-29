import { useEffect, useRef, useState } from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { copyText } from "../clipboard.ts";
import type { RestoreResult, RestoredFile } from "../types.ts";

const FILE_TYPES = ".txt,.md,.csv,.json,.docx,.xlsx,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

/** R7.2, R7.3: paste the AI answer, or give its file, enter the PIN, and get the real names back.
 * A file comes back as the same type of file (contract 0.4.0). Nothing here is stored. */
export function Restore() {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [saved, setSaved] = useState<Omit<RestoredFile, "blob"> | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [pin, setPin] = useState("");
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => () => { setText(""); setResult(null); setFile(null); }, []);

  const restoreFile = async () => {
    if (!file) return;
    setBusy(true);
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
      setPin("");
      setBusy(false);
    }
  };

  const restore = async () => {
    setBusy(true);
    setError(null);
    setCopied(false);
    try {
      setResult(await api.restore(text, pin));
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "Names could not be restored. Please try again.");
    } finally {
      setPin("");
      setBusy(false);
    }
  };

  const clear = () => {
    setText("");
    setFile(null);
    setSaved(null);
    if (picker.current) picker.current.value = "";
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
        <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
      </label>
      <label className="block">
        Or a file
        <input ref={picker} type="file" accept={FILE_TYPES}
               onChange={(e) => { setFile(e.target.files?.[0] ?? null); setSaved(null); }} />
        <span className="muted small">
          Text, Word, Excel, CSV, PDF or a picture. You get the same type of file back. In a PDF or a picture the details
          are written over the codes, and its pages come back as pictures.
        </span>
      </label>
      <div className="actions">
        <label>
          PIN
          <input type="password" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && pin && (text ? void restore() : file && void restoreFile())} />
        </label>
        <button className="primary" disabled={busy || !text.trim() || !pin} onClick={restore}>Restore names</button>
        <button className="primary" disabled={busy || !file || !pin} onClick={restoreFile}>Restore file</button>
        <button disabled={busy} onClick={clear}>Clear</button>
      </div>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {saved && (
        <section className="card" aria-live="polite">
          <h3>File with real details saved</h3>
          <p>
            {saved.name}: {saved.restored === 1 ? "1 code replaced." : `${saved.restored} codes replaced.`}
            {saved.unknown > 0 && ` ${saved.unknown === 1 ? "1 code was" : `${saved.unknown} codes were`} not found on this computer, or could not be read clearly, and stay as they are.`}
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
            {result.unknown_tokens.length > 0 && ` Not found on this computer: ${result.unknown_tokens.join(", ")}.`}
          </p>
          <pre className="result" aria-live="polite">{result.text}</pre>
          <div className="actions">
            <button onClick={async () => {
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
