import { useState, type ReactNode } from "react";

import { api, ApiError } from "../api.ts";
import { DaysSetting, Setting } from "../components/Setting.tsx";
import { useFocusReturn } from "../hooks.ts";
import { useT } from "../i18n.ts";
import { canonicalCode } from "../interaction.ts";
import { daysKept } from "../labels.ts";
import { DAYS_MAX, said as refusal, validDays } from "../signin.ts";
import type { VaultStatus } from "../types.ts";

/** R7.3, R7.4: the password and the PIN, how long names are kept, and one patient's records; below the parts in `before`. */
export function Settings({ status, onChange, before, version }: {
  status: VaultStatus; onChange: (s: VaultStatus) => void; before?: ReactNode; version?: string;
}) {
  const { t } = useT();
  const [password, setPassword] = useState("");
  const [nextPassword, setNextPassword] = useState("");
  const [proof, setProof] = useState("");                 // the password again, for a new PIN
  const [nextPin, setNextPin] = useState("");
  const [days, setDays] = useState(String(status.retention_days ?? ""));
  const [patient, setPatient] = useState("");
  const [patientPin, setPatientPin] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const focusAfter = useFocusReturn(busy);
  // QA-033: the result of an action is shown where it was started, so it is in view.
  type Place = "password" | "pin" | "days" | "patient";
  const [said, setSaid] = useState<{ place: Place; text: string; ok: boolean } | null>(null);
  // A code typed in lower case, with spaces, or with O for 0 is read as that code, the same way
  // Restore names reads it; the screen says how it was read, so nothing is guessed out of sight.
  const code = canonicalCode(patient);
  const readAs = code !== null && code !== patient.trim() ? code : null;

  const run = async (place: Place, work: () => Promise<string>) => {
    focusAfter();
    setBusy(true);
    setSaid(null);
    try {
      setSaid({ place, text: await work(), ok: true });
    } catch (e) {
      setSaid({ place, text: refusal(e, t), ok: false });
    } finally {
      setBusy(false);
    }
  };
  const result = (place: Place) => said?.place === place && (
    <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>
  );

  const saveDays = () => run("days", async () => {
    const n = validDays(days);
    if (n === null) throw new ApiError(t("gate.days.help", { max: DAYS_MAX }), "invalid_retention", 422);
    const s = await api.vault.retention(n);
    onChange(s);
    return daysKept(s.retention_days ?? n);
  });
  const deletePatient = () => run("patient", async () => {
    const counts = await api.vault.deletePatient(code ?? patient.trim(), patientPin);
    setPatient("");
    setPatientPin("");
    setConfirmDelete(false);
    return counts.tokens === 0 && counts.documents === 0
      ? "No records were found for that code."
      : `Deleted: ${counts.documents} file record(s) and ${counts.tokens} code(s).`;
  });
  const changePin = () => run("pin", async () => {
    onChange(await api.vault.changePin(proof, nextPin));
    setProof("");
    setNextPin("");
    return t("set.pin.done");
  });
  const changePassword = () => run("password", async () => {
    onChange(await api.vault.changePassword(password, nextPassword));
    setPassword("");
    setNextPassword("");
    return t("set.password.done");
  });

  return (
    <div className="page settings">
      <h1>{t("nav.settings")}</h1>
      {before}

      <section className="group">
        <h2>{t("set.names")}</h2>
        <Setting name={t("set.password")} note={status.old_key_left && t("set.oldkey")}>
          <form onSubmit={(e) => { e.preventDefault(); void changePassword(); }}>
            <label className="field">{t("set.password.current")}
              <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <label className="field">{t("set.password.new")}
              <input type="password" autoComplete="new-password" value={nextPassword} onChange={(e) => setNextPassword(e.target.value)} />
            </label>
            <button type="submit" disabled={busy || !password || !nextPassword}>{t("set.password.change")}</button>
          </form>
          {result("password")}
        </Setting>
        <Setting name="PIN">
          <form onSubmit={(e) => { e.preventDefault(); void changePin(); }}>
            <label className="field">{t("set.pin.password")}
              <input type="password" autoComplete="current-password" value={proof} onChange={(e) => setProof(e.target.value)} />
            </label>
            <label className="field">{t("set.pin.new")}
              <input type="password" autoComplete="new-password" value={nextPin} onChange={(e) => setNextPin(e.target.value)} />
            </label>
            <button type="submit" disabled={busy || !proof || !nextPin}>{t("set.pin.change")}</button>
          </form>
          {result("pin")}
        </Setting>
        <DaysSetting name={t("set.keep")} value={days} saved={String(status.retention_days ?? "")} max={DAYS_MAX} busy={busy}
          onChange={setDays} onSave={() => void saveDays()}>{result("days")}</DaysSetting>
        <Setting name={t("set.patient")} note={t("set.patient.note")}>
          <form className="delete-patient" onSubmit={(e) => { e.preventDefault(); void deletePatient(); }}>
            <label className="field">{t("set.patient.code")}
              <input value={patient} placeholder="[PATIENT-7K3Q9F]" spellCheck={false} autoComplete="off" autoCapitalize="characters"
                aria-describedby={readAs ? "patient-read-as" : undefined} onChange={(e) => { setPatient(e.target.value); setConfirmDelete(false); }} />
              {readAs && <span id="patient-read-as" className="field-note" aria-hidden="true">Read as {readAs}.</span>}
            </label>
            <label className="field">PIN
              <input type="password" autoComplete="current-password" value={patientPin} onChange={(e) => setPatientPin(e.target.value)} />
            </label>
            <label className="check">
              <input type="checkbox" checked={confirmDelete} onChange={(e) => setConfirmDelete(e.target.checked)} />
              {t("set.patient.confirm")}
            </label>
            <button className="danger" type="submit" disabled={busy || !patient.trim() || !patientPin || !confirmDelete}>{t("set.patient.delete")}</button>
          </form>
          {result("patient")}
        </Setting>
      </section>

      {version && <p className="muted">ClinicSafeAI {version}</p>}
    </div>
  );
}
