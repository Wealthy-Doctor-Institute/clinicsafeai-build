import { useEffect, useState } from "react";

import { api, ApiError } from "../api.ts";
import { ADDABLE, categoryLabel } from "../labels.ts";
import type { WordLists as Lists } from "../types.ts";
import { Spinner } from "./Spinner.tsx";

/** The clinic's word lists (contract 0.9.0, D-47): kept in the encrypted vault and used for every
 * file checked after they are saved. Staff and place names live only in the vault and this screen. */
export function WordLists() {
  const [lists, setLists] = useState<Lists | null>(null);
  const [always, setAlways] = useState<{ text: string; category: string }[]>([]);
  const [never, setNever] = useState<string[]>([]);
  const [word, setWord] = useState("");
  const [type, setType] = useState("DOCTOR");
  const [term, setTerm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    api.wordLists.get().then((l) => { setLists(l); setAlways(l.always); setNever(l.never); })
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "The word lists could not be read."));
  }, []);

  const changed = lists !== null && JSON.stringify({ always, never }) !== JSON.stringify(lists);
  const save = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await api.wordLists.put({ always, never });
      setLists(saved);
      setAlways(saved.always);
      setNever(saved.never);
      setNotice("Saved. The lists are used for every file you add from now on.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The word lists could not be saved.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card word-lists" aria-labelledby="word-lists-title">
      <h2 id="word-lists-title">Clinic word lists</h2>
      <p className="muted small">
        Words your clinic needs handled the same way in every file. They are kept in the encrypted vault on this
        computer and used for every file you add after you save them.
      </p>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {notice && <div className="banner ok" role="status">{notice}</div>}
      {lists === null && !error ? <p className="loading" role="status"><Spinner />Reading the lists…</p> : (
        <div className="lists">
          <div>
            <h3>Always replace</h3>
            <p className="muted small">Staff names, ward names and other names the checks may miss, with how to replace them.</p>
            <ul className="list-rows">
              {always.map((e, i) => (
                <li key={`${e.text}-${i}`}>
                  <span className="word">{e.text}</span>
                  <span className="muted small">{categoryLabel(e.category)}</span>
                  <button className="link danger" aria-label={`Remove ${e.text}`} onClick={() => setAlways(always.filter((_, n) => n !== i))}>Remove</button>
                </li>
              ))}
              {always.length === 0 && <li className="muted small">None yet.</li>}
            </ul>
            <div className="add-row">
              <input aria-label="Word or name to always replace" value={word} maxLength={200} placeholder="For example, Dr. Ana Ruiz"
                onChange={(e) => setWord(e.target.value)} />
              <select aria-label="Replace it as" value={type} onChange={(e) => setType(e.target.value)}>
                {ADDABLE.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
              </select>
              <button disabled={word.trim().length < 2} onClick={() => { setAlways([...always, { text: word.trim(), category: type }]); setWord(""); }}>Add</button>
            </div>
          </div>
          <div>
            <h3>Never replace</h3>
            <p className="muted small">Clinic terms the checks take for names, such as a test or a ward named after a person.
              A number, a date, an email or a web address can't be added. Each one is still shown to you in the review.</p>
            <ul className="list-rows">
              {never.map((t, i) => (
                <li key={`${t}-${i}`}>
                  <span className="word">{t}</span>
                  <button className="link danger" aria-label={`Remove ${t}`} onClick={() => setNever(never.filter((_, n) => n !== i))}>Remove</button>
                </li>
              ))}
              {never.length === 0 && <li className="muted small">None yet.</li>}
            </ul>
            <div className="add-row">
              <input aria-label="Word never to replace" value={term} maxLength={200} placeholder="For example, Heberden"
                onChange={(e) => setTerm(e.target.value)} />
              <button disabled={term.trim().length < 2} onClick={() => { setNever([...never, term.trim()]); setTerm(""); }}>Add</button>
            </div>
          </div>
        </div>
      )}
      <div className="actions">
        <button className="primary" disabled={busy || !changed} onClick={() => void save()}>Save word lists</button>
      </div>
    </section>
  );
}
