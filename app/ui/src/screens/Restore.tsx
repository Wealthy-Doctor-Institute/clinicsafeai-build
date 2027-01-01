import { useDeferredValue, useEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent } from "react";

import { api, ApiError, saveFile } from "../api.ts";
import { useClinic } from "../clinic.ts";
import { copyText } from "../clipboard.ts";
import { isCode, type Piece, pieces, restoredPieces } from "../codes.ts";
import { FileIcon } from "../components/Icon.tsx";
import { Spinner, Working } from "../components/Spinner.tsx";
import { useDelayed, useFocusReturn } from "../hooks.ts";
import { restoredNote } from "../restored.ts";
import type { RestoreResult, RestoredFile } from "../types.ts";

/** After restoring: the result's Copy button, or the PIN field when there is nothing to copy. */
const AFTER_RESTORE = () => document.querySelector("[data-focus='restored']") ?? document.querySelector("[data-focus='pin']");

const FILE_TYPES = ".txt,.md,.csv,.json,.docx,.xlsx,.pdf,.png,.jpg,.jpeg,.tif,.tiff";

const OVER_THE_CODES = /\.(pdf|png|jpe?g|tiff?)$/i;

const EXAMPLE: (string | [code: string, name: string, family: string])[] = [
  ["[PATIENT-7K3Q9F]", "Rosa Delgado", "name"], " has a gout flare that is settling. ", ["[DOCTOR-H2M8LT]", "Dr. Alan Ng", "name"],
  " will call her at ", ["[PHONE-4QX7RB]", "(217) 555-0143", "contact"], " in two weeks.",
];
const EXAMPLE_MS = 900;

/** Before anything is pasted: an invented answer whose codes turn back into names, once. */
function Example() {
  const [done, setDone] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setDone(true), EXAMPLE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <figure className="example" aria-label="Example: the codes in an answer turn back into the real names">
      <p aria-hidden="true" className={done ? "done" : ""}>
        {EXAMPLE.map((part, i) => (typeof part === "string" ? <span key={i}>{part}</span> : (
          <span key={i} className={`swap inline f-${part[2]}`} style={{ "--at": i * 4 } as CSSProperties}><span className="was">{part[0]}</span><span className="now">{part[1]}</span></span>
        )))}
      </p>
      <figcaption className="muted">Example</figcaption>
    </figure>
  );
}

/** An answer with its codes, or with the restored values in the colour of their type; a code that was not
 * restored still looks like one. */
function Answer({ parts, restored }: { parts: Piece[]; restored: boolean }) {
  return (
    <pre className={restored ? "result" : "preview"}>
      {parts.map((p, i) => (p.family ? <mark key={i} className={isCode(p.text) ? "locked" : `back f-${p.family}`}>{p.text}</mark> : p.text))}
    </pre>
  );
}

/** R7.2, R7.3: what the AI gave on the left, pasted or as its file, and the same with the real names on
 * the right. The codes are recognised as soon as the answer is pasted; the PIN turns them into names. A file
 * comes back as the same type of file (contract 0.4.0). Nothing here is stored. */
export function Restore() {
  const clinic = useClinic();                       // signed in: a role takes the place of the PIN
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [saved, setSaved] = useState<Omit<RestoredFile, "blob"> | null>(null);
  const [pin, setPin] = useState("");
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [working, setWorking] = useState<"names" | "file" | null>(null);
  const busy = working !== null;
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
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
    setResult(null);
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
    setSaved(null);
    setCopied(false);
    try {
      const answer = await api.restore(text, pin);
      setAsked(pieces(text));
      setResult(answer);
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "Names could not be restored. Please try again.");
    } finally {
      inFlight.current = false;
      setPin("");
      setWorking(null);
    }
  };

  // QA-022: what was not restored is either a whole code this computer does not have (or has for different
  // details in different files, F-19), or a piece that looks like a code but lost a bracket or a character.
  // The two are said apart.
  const unknownCodes = (result?.unknown_tokens ?? []).filter(isCode);
  const damaged = (result?.unknown_tokens ?? []).filter((piece) => !isCode(piece));

  const clear = () => {
    setText("");
    setPin("");                 // QA-025: Clear empties every field, the PIN included
    setFile(null);
    setSaved(null);
    setResult(null);
    setError(null);
    setCopied(false);
  };

  const choose = (f: File | null | undefined) => {
    if (!f || busy) return;
    setFile(f);
    setError(null);
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    choose(e.dataTransfer.files?.[0]);
  };
  const ready = !busy && (clinic !== null || pin !== "") && (file !== null || text.trim() !== "");
  const go = () => { if (ready) void (file ? restoreFile() : restore()); };
  const replaced = result?.restored ?? saved?.restored;
  const note = saved && restoredNote(saved, Boolean(clinic));
  const settled = useDeferredValue(text);
  const parts = useMemo(() => pieces(settled), [settled]);
  const codes = parts.filter((p) => p.family).length;
  const different = new Set(parts.filter((p) => p.family).map((p) => p.text)).size;
  const [asked, setAsked] = useState<Piece[]>([]);        // the answer the result belongs to
  const restored = useMemo(() => (result ? restoredPieces(asked, result.text) : []), [result, asked]);
  const empty = !text && !file && !result && !saved;
  const count = replaced !== undefined ? (replaced === 1 ? "1 code replaced" : `${replaced} codes replaced`)
    : codes ? `${codes === 1 ? "1 code" : `${codes} codes`}${different < codes ? `, ${different} different` : ""}` : null;

  return (
    <div className={`review restore${empty ? " blank" : ""}`}>
      <header className="lead">
        <h1>Restore names</h1>
        {empty && <p>{clinic ? "Paste the AI’s answer or add its file. The codes turn back into the real names."
          : "Paste the AI’s answer or add its file, then enter your PIN. The codes turn back into the real names, on this computer only."}</p>}
      </header>
      <div className="desk-pair">
        <section className={`restore-card given${over ? " over" : ""}`} aria-label="From the AI" onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)} onDrop={drop}>
          <header>
            <h2>From the AI</h2>
            {!empty && <button className="quiet" type="button" disabled={busy} onClick={clear}>Clear</button>}
          </header>
          {file ? (
            <div className="chosen-file">
              <FileIcon source={/\.(xlsx|csv)$/i.test(file.name) ? "xlsx" : OVER_THE_CODES.test(file.name) ? "pdf" : "txt"} size={36} />
              <strong className="file" title={file.name}>{file.name}</strong>
              {OVER_THE_CODES.test(file.name) && <p className="muted">In a PDF or a picture, names are written over the codes that can be read.</p>}
              <button aria-label="Remove this file" disabled={busy} onClick={() => setFile(null)}>Remove</button>
            </div>
          ) : (
            <>
              <textarea aria-label="AI answer" placeholder="Paste the AI’s answer" value={text} spellCheck={false} disabled={busy} autoFocus
                onChange={(e) => { setText(e.target.value); setResult(null); setSaved(null); }} />
              {!text && (
                <div className="or-file">
                  <p className="muted">or drop its file here</p>
                  <button type="button" disabled={busy} onClick={() => input.current?.click()}>Choose a file</button>
                </div>
              )}
            </>
          )}
          <input ref={input} type="file" accept={FILE_TYPES} hidden onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
        </section>

        <section className="restore-card real" aria-label="With real names">
          <header>
            <h2>With real names</h2>
            {count && <span className="figures muted">{count}</span>}
          </header>
          <div className="half" aria-live="polite">
            {empty && <Example />}
            {unknownCodes.length > 0 && (
              <p className="banner warn" role="status">
                Not found {clinic ? "in the clinic’s names" : "on this computer"}: {unknownCodes.join(", ")}. If it was made here, it stands for
                different details in different files: restore the whole answer, with its other codes.
              </p>
            )}
            {damaged.length > 0 && (
              <p className="banner warn" role="status">
                {damaged.length === 1 ? "This looks like a code but is incomplete, so it was" : "These look like codes but are incomplete, so they were"} left
                as written: {damaged.join(", ")}. Check whether a bracket or a character was lost on the way.
              </p>
            )}
            {slow && <Working>{working === "file" ? "Writing the real names into the file. A PDF or a picture can take up to a minute." : "Putting the real names back…"}</Working>}
            {result && <Answer parts={restored} restored />}
            {!result && settled && codes > 0 && <Answer parts={parts} restored={false} />}
            {!result && settled.trim() && codes === 0 && <p className="muted">There is no complete code such as [PATIENT-7K3Q9F] in this text.</p>}
            {saved && (
              <>
                {note && <p className="banner warn" role="status">{note}</p>}
                <p className="banner ok">Saved as {saved.name}.</p>
              </>
            )}
          </div>
          <footer>
            {copied && (
              <p className="banner warn">
                Copied with real patient details. Windows clipboard history (Win + V) and cloud clipboard sync keep copies: clear them when you are done.
              </p>
            )}
            {error && <p className="banner stop" role="alert">{error}</p>}
            {result || saved ? (
              <div className="actions">
                {result && (
                  <button className="primary" data-focus="restored" onClick={async () => {
                    if (await copyText(result.text)) setCopied(true);
                    else setError("Copying is not available here. Select the text and copy it yourself.");
                  }}>Copy</button>
                )}
                <span className="muted">Real patient details: do not send this to an AI service.</span>
              </div>
            ) : (
              <form className="actions" onSubmit={(e) => { e.preventDefault(); go(); }}>
                {!clinic && (
                  <label className="inline">PIN
                    <input type="password" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)} data-focus="pin"
                      onKeyDown={(e) => { if (e.repeat && e.key === "Enter") e.preventDefault(); }} />
                  </label>
                )}
                <button className="primary" type="submit" disabled={!ready} aria-busy={busy}>{busy ? <><Spinner />Restoring…</> : "Restore names"}</button>
              </form>
            )}
          </footer>
        </section>
      </div>
    </div>
  );
}
