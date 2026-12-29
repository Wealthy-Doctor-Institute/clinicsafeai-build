import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { api, ApiError } from "../api.ts";
import { useFocusReturn } from "../hooks.ts";
import { categoryName, useT } from "../i18n.ts";
import { ADDABLE } from "../labels.ts";
import type { WordLists as Lists } from "../types.ts";
import { Setting } from "./Setting.tsx";
import { Spinner } from "./Spinner.tsx";

type Row = { text: string; about?: string };
type Change = (now: Lists) => Partial<Lists>;

/** The words of one list, each with Remove. */
function Words({ rows, busy, onRemove }: { rows: Row[]; busy: boolean; onRemove: (at: number) => void }) {
  const { t } = useT();
  if (!rows.length) return null;
  return (
    <ul className="words">
      {rows.map((row, i) => (
        <li key={`${row.text}-${i}`}>
          <strong>{row.text}</strong>
          {row.about && <span className="muted">{row.about}</span>}
          <button className="quiet" disabled={busy} aria-label={`${t("words.remove")} ${row.text}`} onClick={() => onRemove(i)}>{t("words.remove")}</button>
        </li>
      ))}
    </ul>
  );
}

function AddWord({ label, example, busy, onAdd, children }: {
  label: string; example: string; busy: boolean; onAdd: (word: string) => Promise<boolean>; children?: ReactNode;
}) {
  const { t } = useT();
  const [word, setWord] = useState("");
  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (await onAdd(word.trim())) setWord("");
  };
  return (
    <form className="add-word" onSubmit={(e) => void add(e)}>
      <input aria-label={label} value={word} maxLength={200} placeholder={example} onChange={(e) => setWord(e.target.value)} />
      {children}
      <button type="submit" disabled={busy || word.trim().length < 2}>{t("words.add")}</button>
    </form>
  );
}

/** The clinic's word lists (contract 0.9.0, D-47): kept in the encrypted vault and used for every file
 * added after a change, which is saved as it is made. Staff and place names live only in the vault and
 * this screen. */
export function WordLists() {
  const { t, language } = useT();
  const [lists, setLists] = useState<Lists | null>(null);
  const [type, setType] = useState("DOCTOR");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const focusAfter = useFocusReturn(busy);

  useEffect(() => {
    api.wordLists.get().then(setLists)
      .catch((e: unknown) => setSaid({ ok: false, text: e instanceof ApiError ? e.message : t("words.unread") }));
  }, []);

  // A colleague may have saved a word since these lists were read (D-62): then the change is made again, to theirs.
  const put = async (change: Change, now: Lists, tries = 3): Promise<Lists> => {
    try {
      return await api.wordLists.put({ always: now.always, never: now.never, remembered: now.remembered ?? [], version: now.version, ...change(now) });
    } catch (e) {
      if (tries > 1 && e instanceof ApiError && e.code === "word_lists_changed") return put(change, await api.wordLists.get(), tries - 1);
      throw e;
    }
  };
  const save = async (change: Change): Promise<boolean> => {
    if (!lists) return false;
    focusAfter();
    setBusy(true);
    setSaid(null);
    try {
      setLists(await put(change, lists));
      setSaid({ ok: true, text: t("words.saved") });
      return true;
    } catch (e) {
      setSaid({ ok: false, text: e instanceof ApiError ? e.message : t("words.unsaved") });
      return false;
    } finally {
      setBusy(false);
    }
  };
  const same = (a: object, b: object) => JSON.stringify(a) === JSON.stringify(b);
  const { always = [], never = [], remembered = [], hidden = 0 } = lists ?? {};

  return (
    <section className="group word-lists" aria-labelledby="word-lists-title">
      <h2 id="word-lists-title">{t("words.title")}</h2>
      {lists === null && !said && <p className="loading" role="status"><Spinner />{t("words.reading")}</p>}
      {lists && (
        <>
          <Setting name={t("words.always")}>
            <Words busy={busy} rows={always.map((e) => ({ text: e.text, about: categoryName(e.category, language) }))}
              onRemove={(i) => void save((l) => ({ always: l.always.filter((e) => !same(e, always[i])) }))} />
            <AddWord label={t("words.always.label")} example="Dr. Ana Ruiz" busy={busy} onAdd={(text) => save((l) => ({ always: [...l.always, { text, category: type }] }))}>
              <select aria-label={t("words.as")} value={type} onChange={(e) => setType(e.target.value)}>
                {ADDABLE.map((c) => <option key={c} value={c}>{categoryName(c, language)}</option>)}
              </select>
            </AddWord>
          </Setting>
          <Setting name={t("words.never")}>
            <Words busy={busy} rows={never.map((text) => ({ text }))} onRemove={(i) => void save((l) => ({ never: l.never.filter((w) => w !== never[i]) }))} />
            <AddWord label={t("words.never.label")} example="Heberden" busy={busy} onAdd={(text) => save((l) => ({ never: [...l.never, text] }))} />
          </Setting>
          {remembered.length > 0 && (
            <Setting name={t("words.remembered")}>
              <Words busy={busy} onRemove={(i) => void save((l) => ({ remembered: l.remembered?.filter((e) => !same(e, remembered[i])) }))} rows={remembered.map((e) => ({
                text: e.text,
                about: [e.action === "replace" ? t("words.hidden") : t("words.shown"), e.on].filter(Boolean).join(", "),
              }))} />
            </Setting>
          )}
          {hidden > 0 && <p className="muted">{t("words.unseen", { n: hidden })}</p>}
        </>
      )}
      {said && <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>}
    </section>
  );
}
