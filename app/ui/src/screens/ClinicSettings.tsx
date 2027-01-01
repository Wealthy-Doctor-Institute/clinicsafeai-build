import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { api, ApiError } from "../api.ts";
import { useClinic, type ClinicStatus } from "../clinic.ts";
import { Segments } from "../components/Icon.tsx";
import { Passphrase } from "../components/Passphrase.tsx";
import { DaysField, Setting } from "../components/Setting.tsx";
import { useFocusReturn } from "../hooks.ts";
import { useT } from "../i18n.ts";
import { canonicalCode } from "../interaction.ts";
import { waitOr } from "./SignIn.tsx";

const DAYS_MAX = 3650;
type Place = "password" | "days" | "patient" | "recovery" | "names";

/** Settings on the clinic's server: one's own password, and for a manager the server itself. */
export function ClinicSettings({ before, version, installed = false }: { before?: ReactNode; version?: string; installed?: boolean }) {
  const { t, language } = useT();
  const roles = useClinic()?.user.roles ?? [];
  const manages = roles.includes("manage");
  const brings = installed && roles.includes("restore");
  const [namesHere, setNamesHere] = useState<"password" | "earlier_pin" | null>(null);     // saved on this computer before it worked with the server
  const [pin, setPin] = useState("");
  const [status, setStatus] = useState<ClinicStatus | null>(null);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [days, setDays] = useState("");
  const [keeping, setKeeping] = useState<"all" | "days">("all");        // until somebody removes them, or for so many days (D-69)
  const [patient, setPatient] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [proof, setProof] = useState("");              // the manager's password, for what cannot be taken back
  const [recoveryProof, setRecoveryProof] = useState("");
  const [passphrase, setPassphrase] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ place: Place; text: string; ok: boolean } | null>(null);
  const focusAfter = useFocusReturn(busy);

  useEffect(() => {
    if (manages) api.clinic.status().then((s) => { setStatus(s); setDays(String(s.retention_days || 365)); setKeeping(s.retention_days ? "days" : "all"); }, () => undefined);
  }, [manages]);

  useEffect(() => {
    if (brings) api.connection.get().then((c) => setNamesHere(c.names_here ? c.names_open_with ?? "password" : null), () => undefined);
  }, [brings]);

  const run = (place: Place, work: () => Promise<string>) => async (e?: FormEvent) => {
    e?.preventDefault();
    if (busy) return;
    focusAfter();
    setBusy(true);
    setSaid(null);
    try {
      setSaid({ place, text: await work(), ok: true });
    } catch (err) {
      setSaid({ place, text: waitOr(err), ok: false });
    } finally {
      setBusy(false);
    }
  };
  const result = (place: Place) => said?.place === place && said.text && (
    <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>
  );
  const code = canonicalCode(patient);

  const changePassword = run("password", async () => {
    await api.session.password(current, next);
    setCurrent("");
    setNext("");
    return t("me.password.changed");
  });
  const saveDays = run("days", async () => {
    const n = Number(days);
    if (!Number.isInteger(n) || n < 1 || n > DAYS_MAX) throw new ApiError(t("server.days.invalid"), "invalid_retention", 422);
    setStatus(await api.clinic.retention(n));
    return t("prefs.saved");
  });
  const keepAll = run("days", async () => {
    setStatus(await api.clinic.retention(0));
    return t("prefs.saved");
  });
  // Keeping everything holds at once; a period only with its Save, because it deletes what is older.
  const chooseKeeping = (value: "all" | "days") => {
    setKeeping(value);
    setSaid(null);
    if (value === "all" && status?.retention_days) void keepAll();
  };
  const deletePatient = run("patient", async () => {
    const counts = await api.clinic.deletePatient(code ?? patient.trim(), proof);
    setPatient("");
    setProof("");
    setConfirmed(false);
    return counts.tokens === 0 && counts.documents === 0 ? t("server.patient.none") : t("server.patient.done", { files: counts.documents, codes: counts.tokens });
  });
  const bringNames = run("names", async () => {
    try {
      const { added, already, left, deleted, clashes } = await api.connection.names(pin);
      return [t("names.done", { n: added }), already ? t("names.already", { n: already }) : "", left ? t("names.left", { n: left }) : "",
        deleted ? t("names.deleted", { n: deleted }) : "",
        clashes.length ? t("names.clashes", { codes: clashes.join(", ") }) : ""].filter(Boolean).join("\n");
    } finally {
      setPin("");
    }
  });
  const newPassphrase = run("recovery", async () => {
    setPassphrase((await api.clinic.recovery(recoveryProof)).recovery_passphrase);
    setRecoveryProof("");
    return "";
  });

  if (passphrase) {
    return (
      <div className="page settings">
        <section className="group padded">
          <Passphrase passphrase={passphrase} title="Save the new recovery passphrase" onDone={() => setPassphrase(null)}>
            It is shown only now: write it down and keep it in a safe place away from the server. The one before it still opens copies that
            were taken from the server earlier, and nothing else.
          </Passphrase>
        </section>
      </div>
    );
  }
  return (
    <div className="page settings">
      <h1>{t("nav.settings")}</h1>
      {before}
      <section className="group">
        <h2>{t("me.title")}</h2>
        <Setting name={t("me.password")}>
          <form onSubmit={(e) => void changePassword(e)}>
            <label className="field">{t("me.password.current")}
              <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></label>
            <label className="field">{t("me.password.new")}
              <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></label>
            <button type="submit" disabled={busy || !current || !next}>{t("me.password.change")}</button>
          </form>
          {result("password")}
        </Setting>
        {namesHere && (
          <Setting name={t("names.title")} note={t("names.note")}>
            <form onSubmit={(e) => void bringNames(e)}>
              <label className="field">{t(namesHere === "earlier_pin" ? "names.pin" : "names.password")}
                <input type="password" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)} /></label>
              <button type="submit" disabled={busy || !pin}>{t("names.go")}</button>
            </form>
            {result("names")}
          </Setting>
        )}
      </section>
      {status && (
        <section className="group">
          <h2>{t("server.title")}</h2>
          {status.models_failed && <p className="banner stop" role="alert">{t("server.models")}</p>}
          {status.public_network && <p className="banner warn" role="alert">{t("server.public")}</p>}
          <Setting name={t("server.address")} note={t("server.address.note")}>
            <ul className="addresses">{status.addresses.map((a) => <li key={a} className="code">{a}{status.port === 8443 ? "" : `:${status.port}`}</li>)}</ul>
          </Setting>
          <Setting name={t("server.check")}><p className="code check-code">{status.check_code}</p></Setting>
          <Setting name={t("server.backup")} note={t("server.backup.note")}>
            <p>{status.last_backup ? new Intl.DateTimeFormat(language, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(status.last_backup)) : t("server.backup.none")}</p>
          </Setting>
          <Setting name={t("server.keep")}>
            <Segments label={t("server.keep")} value={keeping} onChoose={chooseKeeping} disabled={busy}
              choices={[{ value: "all", name: t("server.keep.all") }, { value: "days", name: t("server.keep.days") }]} />
            {keeping === "days" && <DaysField name={t("server.keep.days")} value={days} saved={String(status.retention_days)} max={DAYS_MAX} busy={busy}
              onChange={setDays} onSave={() => void saveDays()} />}
            {result("days")}
          </Setting>
          <Setting name={t("server.recovery")} note={t("server.recovery.note")}>
            <form onSubmit={(e) => void newPassphrase(e)}>
              <label className="field">{t("me.password.yours")}
                <input type="password" autoComplete="current-password" value={recoveryProof} onChange={(e) => setRecoveryProof(e.target.value)} /></label>
              <button type="submit" disabled={busy || !recoveryProof}>{t("server.recovery.new")}</button>
            </form>
            {result("recovery")}
          </Setting>
          <Setting name={t("set.patient")} note={t("server.patient.note")}>
            <form className="delete-patient" onSubmit={(e) => void deletePatient(e)}>
              <label className="field">{t("set.patient.code")}
                <input value={patient} placeholder="[PATIENT-7K3Q9F]" spellCheck={false} autoComplete="off" autoCapitalize="characters"
                  onChange={(e) => { setPatient(e.target.value); setConfirmed(false); }} /></label>
              <label className="field">{t("me.password.yours")}
                <input type="password" autoComplete="current-password" value={proof} onChange={(e) => setProof(e.target.value)} /></label>
              <label className="check"><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />{t("set.patient.confirm")}</label>
              <button className="danger" type="submit" disabled={busy || !patient.trim() || !proof || !confirmed}>{t("set.patient.delete")}</button>
            </form>
            {result("patient")}
          </Setting>
        </section>
      )}
      {version && <p className="muted">ClinicSafeAI {version}</p>}
    </div>
  );
}
