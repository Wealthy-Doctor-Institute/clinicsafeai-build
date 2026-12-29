import { useState, type KeyboardEvent } from "react";

import { api, ApiError } from "../api.ts";
import { useClinic } from "../clinic.ts";
import { DaysSetting, Setting } from "../components/Setting.tsx";
import { useFocusReturn } from "../hooks.ts";
import { useT, type Key } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";
import type { Preferences } from "../types.ts";

/** Download format chosen first, by source type: "same" is the type of the file (D-33), the others
 * are among contracts.EXPORT_FORMATS for that type. A CSV file has no other. */
const FORMAT_CHOICES: Record<string, string[]> = {
  txt: ["same", "md", "txt"], docx: ["same", "md", "txt"], pdf: ["same", "md", "txt"],
  xlsx: ["same", "md", "txt"], json: ["same", "md", "txt"], image: ["same", "pdf", "md", "txt"],
};
const LANGUAGES = ["en", "zh-CN"] as const;
const HISTORY_DAYS_MAX = 365;

/** Preferences of this computer (contract 0.4.0): no patient details are stored here. Each choice is
 * saved as it is made; the days, which delete older tasks, have a button of their own. */
export function Workstation({ prefs, onChange }: { prefs: Preferences; onChange: (prefs: Preferences) => void }) {
  const { t, language } = useT();
  const clinic = useClinic();
  const [days, setDays] = useState(String(prefs.history_retention_days));
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const focusAfter = useFocusReturn(busy);

  const save = async (change: Partial<Preferences>, done?: string) => {
    focusAfter();
    setBusy(true);
    setSaid(null);
    try {
      onChange(await api.preferences.put(change));
      if (done) setSaid({ ok: true, text: done });
    } catch (e) {
      setSaid({ ok: false, text: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };
  const saveDays = () => {
    const n = Number(days);
    if (!Number.isInteger(n) || n < 1 || n > HISTORY_DAYS_MAX) setSaid({ ok: false, text: t("prefs.invalid") });
    else void save({ history_retention_days: n }, t("prefs.saved"));
  };

  // The two languages are one stop for Tab; the arrow keys move between them and choose (WAI-ARIA
  // radio group), as with any set of radio buttons.
  const arrows = (e: KeyboardEvent<HTMLButtonElement>, at: number) => {
    const next = rovingIndex(e.key, at, LANGUAGES.length, { ends: false });
    if (next === null) return;
    e.preventDefault();
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
    if (prefs.language !== LANGUAGES[next]) void save({ language: LANGUAGES[next] });
  };

  return (
    <section className="group">
      <h2>{t(clinic ? "prefs.title.clinic" : "prefs.title")}</h2>
      <Setting name={t("prefs.language")} note={language === "en" ? undefined : t("prefs.language.note")}>
        <span className="seg" role="radiogroup" aria-label={t("prefs.language")}>
          {LANGUAGES.map((l, i) => (
            <button key={l} role="radio" aria-checked={prefs.language === l} className={prefs.language === l ? "on" : ""}
              tabIndex={i === Math.max(0, LANGUAGES.indexOf(prefs.language)) ? 0 : -1} onKeyDown={(e) => arrows(e, i)}
              onClick={() => void save({ language: l })}>{l === "en" ? "English" : "简体中文"}</button>
          ))}
        </span>
      </Setting>
      <Setting name={t("prefs.density")} id="density">
        <select id="density" value={prefs.density} onChange={(e) => void save({ density: e.target.value as Preferences["density"] })}>
          <option value="standard">{t("prefs.density.standard")}</option>
          <option value="compact">{t("prefs.density.compact")}</option>
        </select>
      </Setting>
      <Setting name={t("prefs.clipboard")} id="clipboard">
        <input id="clipboard" type="checkbox" checked={prefs.clipboard_warning} onChange={(e) => void save({ clipboard_warning: e.target.checked })} />
      </Setting>
      <DaysSetting name={t("prefs.history")} value={days} saved={String(prefs.history_retention_days)} max={HISTORY_DAYS_MAX} busy={busy}
        onChange={setDays} onSave={saveDays} />
      <details>
        <summary>{t("prefs.formats")}</summary>
        {Object.entries(FORMAT_CHOICES).map(([source, choices]) => (
          <Setting key={source} name={t(`source.${source}` as Key)} id={`format-${source}`}>
            <select id={`format-${source}`} value={choices.includes(prefs.default_formats[source]) ? prefs.default_formats[source] : "same"}
              onChange={(e) => void save({ default_formats: { ...prefs.default_formats, [source]: e.target.value } })}>
              {choices.map((c) => <option key={c} value={c}>{c === "same" ? t("prefs.same") : `.${c}`}</option>)}
            </select>
          </Setting>
        ))}
      </details>
      {said && <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>}
    </section>
  );
}
