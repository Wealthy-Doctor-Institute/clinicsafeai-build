import { useEffect, useState } from "react";

import { api, ApiError } from "../api.ts";
import type { RestoreResult } from "../types.ts";

/** R7.2, R7.3: paste the AI answer, enter the PIN, see the real names. Nothing here is stored. */
export function Restore() {
  const [text, setText] = useState("");
  const [pin, setPin] = useState("");
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => () => { setText(""); setResult(null); }, []);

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
    setResult(null);
    setError(null);
    setCopied(false);
  };

  return (
    <div className="page restore">
      <h1>Restore names</h1>
      <p className="muted">Paste the AI answer. Codes such as [PATIENT-7K3Q9F] are replaced with the real details stored on this computer.</p>
      <label className="block">
        AI answer
        <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
      </label>
      <div className="actions">
        <label>
          PIN
          <input type="password" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && text && pin && void restore()} />
        </label>
        <button className="primary" disabled={busy || !text.trim() || !pin} onClick={restore}>Restore names</button>
        <button disabled={busy} onClick={clear}>Clear</button>
      </div>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {result && (
        <section className="card">
          <h3>Answer with real details</h3>
          <p className="muted">
            {result.restored === 1 ? "1 code replaced." : `${result.restored} codes replaced.`}
            {result.unknown_tokens.length > 0 && ` Not found on this computer: ${result.unknown_tokens.join(", ")}.`}
          </p>
          <pre className="result" aria-live="polite">{result.text}</pre>
          <div className="actions">
            <button onClick={async () => { await navigator.clipboard.writeText(result.text); setCopied(true); }}>Copy</button>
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
