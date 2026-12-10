import { useState, type KeyboardEvent } from "react";
import { Spinner } from "../components/Spinner.tsx";

import { api, ApiError } from "../api.ts";
import { useFocusReturn } from "../hooks.ts";
import { useT, type Key } from "../i18n.ts";
import { rovingIndex } from "../interaction.ts";
import type { Health, Preferences } from "../types.ts";

/** Download format chosen first, by source type: "same" is the type of the file (D-33), the others
 * are among contracts.EXPORT_FORMATS for that type. */
export const FORMAT_CHOICES: Record<string, string[]> = {
  txt: ["same", "md", "txt"], docx: ["same", "md", "txt"], pdf: ["same", "md", "txt"], csv: ["same"],
  xlsx: ["same", "md", "txt"], json: ["same", "md", "txt"], image: ["same", "pdf", "md", "txt"],
};

interface Props {
  prefs: Preferences;
  health: Health | null;
  onChange: (prefs: Preferences) => void;
}

/** Workstation preferences (contract 0.4.0): no patient details are stored here. */
export function Workstation({ prefs, health, onChange }: Props) {
  const { t } = useT();
  const [draft, setDraft] = useState<Preferences>(prefs);
  const [days, setDays] = useState(String(prefs.history_retention_days));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const focusAfter = useFocusReturn(busy);

  const save = async () => {
    const n = Number(days);
    if (!Number.isInteger(n) || n < 1 || n > 365) {
      setError(t("prefs.invalid"));
      return;
    }
    focusAfter();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await api.preferences.put({ ...draft, history_retention_days: n });
      setDraft(saved);
      onChange(saved);
      setNotice(t("prefs.saved"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  // The two languages are one stop for Tab; the arrow keys move between them and choose (WAI-ARIA
  // radio group), as with any set of radio buttons.
  const LANGUAGES = ["en", "zh-CN"] as const;
  const arrows = (e: KeyboardEvent<HTMLButtonElement>, at: number) => {
    const next = rovingIndex(e.key, at, LANGUAGES.length, { ends: false });
    if (next === null) return;
    e.preventDefault();
    (e.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus();
    if (draft.language !== LANGUAGES[next]) void language(LANGUAGES[next]);
  };

  // Language takes effect at once, like his: the choice is saved straight away.
  const language = async (value: Preferences["language"]) => {
    setDraft((d) => ({ ...d, language: value }));
    try {
      onChange(await api.preferences.put({ language: value }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  return (
    <section className="card">
      <h2>{t("prefs.title")}</h2>
      <p className="muted small">{t("prefs.lede")}</p>
      {error && <div className="banner stop" role="alert">{error}</div>}
      {notice && <div className="banner ok" role="status">{notice}</div>}

      <div className="field">
        <span className="label">{t("prefs.language")}</span>
        <div className="segmented" role="radiogroup" aria-label={t("prefs.language")}>
          {LANGUAGES.map((l, i) => (
            <button key={l} role="radio" aria-checked={draft.language === l} className={draft.language === l ? "on" : ""}
              tabIndex={i === Math.max(0, LANGUAGES.indexOf(draft.language)) ? 0 : -1} onKeyDown={(e) => arrows(e, i)}
              onClick={() => void language(l)}>{l === "en" ? "English" : "简体中文"}</button>
          ))}
        </div>
        <p className="muted small">{t("prefs.language.note")}</p>
      </div>

      <label className="field">
        <span className="label">{t("prefs.density")}</span>
        <select value={draft.density} onChange={(e) => setDraft({ ...draft, density: e.target.value as Preferences["density"] })}>
          <option value="standard">{t("prefs.density.standard")}</option>
          <option value="compact">{t("prefs.density.compact")}</option>
        </select>
      </label>

      <div className="field">
        <span className="label">{t("prefs.formats")}</span>
        <div className="formats">
          {Object.entries(FORMAT_CHOICES).map(([source, choices]) => (
            <label key={source}>
              {t(`source.${source}` as Key)}
              <select value={choices.includes(draft.default_formats[source]) ? draft.default_formats[source] : "same"}
                disabled={choices.length < 2}
                onChange={(e) => setDraft({ ...draft, default_formats: { ...draft.default_formats, [source]: e.target.value } })}>
                {choices.map((c) => <option key={c} value={c}>{c === "same" ? t("prefs.same") : `.${c}`}</option>)}
              </select>
            </label>
          ))}
        </div>
      </div>

      <label className="check">
        <input type="checkbox" checked={draft.clipboard_warning}
          onChange={(e) => setDraft({ ...draft, clipboard_warning: e.target.checked })} />
        {t("prefs.clipboard")}
      </label>

      <label className="field">
        <span className="label">{t("prefs.history")}</span>
        <input type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} />
      </label>

      <div className="actions between">
        <span className="muted small">{health ? `${t("prefs.about")}: ClinicSafeAI · ${t("prefs.version", { v: health.engine_version })}` : ""}</span>
        <button className="primary" disabled={busy} aria-busy={busy} onClick={() => void save()}>{busy && <Spinner />}{t("prefs.save")}</button>
      </div>
    </section>
  );
}
