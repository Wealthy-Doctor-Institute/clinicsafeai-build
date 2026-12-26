import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { PinField } from "../components/PinField.tsx";
import { DaysSetting, Setting } from "../components/Setting.tsx";
import { Spinner } from "../components/Spinner.tsx";

import { api, ApiError } from "../api.ts";
import { useFocusReturn } from "../hooks.ts";
import { useT } from "../i18n.ts";
import { canonicalCode } from "../interaction.ts";
import { daysKept } from "../labels.ts";
import {
  NO_KEY_ON_MAC, NO_KEY_PIN, NO_KEY_RECOVER, PASSPHRASE_CHARACTERS, WITHOUT_PASSPHRASE, afterUnlockRefusal, onMac,
  passphraseCount, passphraseNote, recoveryFirst,
} from "../signin.ts";
import type { VaultStatus } from "../types.ts";

// R7.3, R7.5, spec 9.4: first-run setup, unlock with the PIN, recovery with the passphrase.
// PINs and the passphrase live in component state only while the form is open.

const PIN_MIN = 6;
const PIN_MAX = 64;
const DAYS_MAX = 3650;           // contract 0.6.0 RetentionDays
const DAYS_HELP = `Please enter how many days to keep records: a whole number from 1 to ${DAYS_MAX}.`;

function waitText(seconds: number, what: string): string {
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  return `Too many wrong ${what}. Please wait ${minutes} minute${minutes === 1 ? "" : "s"}, then try again.`;
}

function validDays(text: string): number | null {
  const n = Number(text);
  return /^\d+$/.test(text.trim()) && Number.isInteger(n) && n >= 1 && n <= DAYS_MAX ? n : null;
}

/** Seconds left of a wait that ends at `until` (a time in milliseconds); looked at four times a second,
 * so the button comes back within a moment of the wait ending. */
function useCountdown(until: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (until === null) return undefined;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, [until]);
  return until === null ? 0 : Math.max(0, Math.ceil((until - now) / 1000));
}

function message(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "pin_locked" && e.retryAfter) return waitText(e.retryAfter, "PINs");
    if (e.code === "recovery_locked" && e.retryAfter) return waitText(e.retryAfter, "recovery passphrases");
    return e.message;
  }
  return "Something went wrong. Please try again.";
}

type Note = [text: string | null, tone: "ok" | "warn" | "muted"];

/** The line under a new PIN: nothing until a character is typed. */
function lengthNote(pin: string): Note {
  if (!pin) return [null, "muted"];
  if (pin.length < PIN_MIN) return [`${PIN_MIN - pin.length} more`, "muted"];
  if (pin.length > PIN_MAX) return [`At most ${PIN_MAX} characters.`, "warn"];
  return [null, "muted"];
}

/** The line under "enter it again". */
function matchNote(pin: string, again: string): Note {
  if (!again) return [null, "muted"];
  if (again === pin) return ["✓ The PINs match.", "ok"];
  if (again.length >= pin.length) return ["The PINs don't match yet.", "warn"];
  return [null, "muted"];
}

export function Setup({ onDone }: { onDone: (status: VaultStatus) => void }) {
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [days, setDays] = useState("365");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);
  const [passphrase, setPassphrase] = useState<string | null>(null);
  const [status, setStatus] = useState<VaultStatus | null>(null);
  const [stored, setStored] = useState(false);

  const refuse = (text: string) => {
    setError(text);
    setShake((n) => n + 1);
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (pin.length < PIN_MIN || pin.length > PIN_MAX) return refuse(`Please choose a PIN of ${PIN_MIN} to ${PIN_MAX} characters.`);
    if (pin !== again) return refuse("The two PINs do not match.");
    const n = validDays(days);
    if (n === null) return setError(DAYS_HELP);
    setBusy(true);
    try {
      const out = await api.vault.setup(pin, n);
      setPassphrase(out.recovery_passphrase);
      setStatus(out.vault);
    } catch (err) {
      setError(message(err));
    } finally {
      setPin("");
      setAgain("");
      setBusy(false);
    }
  };

  if (passphrase && status) {
    const groups = passphrase.split("-");
    return (
      <div className="gate-form">
        <h1>Save your recovery passphrase</h1>
        <p>
          If you forget your PIN or move to a new computer, this is the only way back to your saved names. It is shown
          only now: write it down and keep it away from this computer.
        </p>
        <p className="passphrase">
          <span className="rows">
            {groups.map((g, i) => (
              <span key={i} className="pair"><span className="grp">{g}</span>{i < groups.length - 1 && <span className="sep">-</span>}</span>
            ))}
          </span>
        </p>
        <p className="muted">There is no letter O, I or L: those are the digits 0 and 1.</p>
        <label className="check">
          <input type="checkbox" checked={stored} onChange={(e) => setStored(e.target.checked)} />
          I have stored the recovery passphrase somewhere safe.
        </label>
        <button className="primary wide" disabled={!stored} onClick={() => { setPassphrase(null); onDone(status); }}>
          Continue
        </button>
      </div>
    );
  }

  const [lenText, lenTone] = lengthNote(pin);
  const [matchText, matchTone] = matchNote(pin, again);
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Set up ClinicSafeAI</h1>
      <p>Your PIN opens the patient names saved on this computer.</p>
      <PinField label={`Choose a PIN (${PIN_MIN} or more characters)`} value={pin} onChange={setPin} autoComplete="new-password"
        autoFocus note={lenText} noteTone={lenTone} shake={shake} invalid={Boolean(error) && pin.length < PIN_MIN} />
      <PinField label="Enter the PIN again" value={again} onChange={setAgain} autoComplete="new-password"
        note={matchText} noteTone={matchTone} invalid={matchTone === "warn"} />
      <label className="field">
        Delete names not used for (days)
        <input type="number" min={1} max={DAYS_MAX} step={1} value={days} onChange={(e) => setDays(e.target.value)} />
      </label>
      {error && <div className="banner stop" role="alert">{error}</div>}
      <button className="primary wide" type="submit" disabled={busy} aria-busy={busy}>{busy ? <><Spinner />Setting up the encrypted records…</> : "Set up"}</button>
    </form>
  );
}

export function Unlock({ onDone, status, closedFiles = 0 }: {
  onDone: (status: VaultStatus) => void; status?: VaultStatus; closedFiles?: number;
}) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);
  // D-52: the saved names are here, the key to them is not. No PIN can open them, so the recovery
  // form comes first, when the app opens in that state and when Unlock is answered with it.
  const [noKey, setNoKey] = useState(() => recoveryFirst(status));
  const [recovering, setRecovering] = useState(() => recoveryFirst(status));
  // QA-029: the wait after five wrong PINs is shown as soon as it starts, and when the app is
  // opened again while it runs (the status carries it); Unlock stays off until it is over.
  const [waitUntil, setWaitUntil] = useState<number | null>(
    status?.pin_wait_seconds ? Date.now() + status.pin_wait_seconds * 1000 : null);
  const waitLeft = useCountdown(waitUntil);
  const waiting = waitUntil !== null && waitLeft > 0;
  useEffect(() => {
    if (waitUntil !== null && waitLeft === 0 && Date.now() >= waitUntil) setWaitUntil(null);
  }, [waitUntil, waitLeft]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (waiting) return;
    setBusy(true);
    setError(null);
    try {
      onDone(await api.vault.unlock(pin));
    } catch (err) {
      const next = err instanceof ApiError ? afterUnlockRefusal(err.code, err.retryAfter) : "message";
      if (next === "wait" && err instanceof ApiError && err.retryAfter) {
        setWaitUntil(Date.now() + err.retryAfter * 1000);
      } else if (next === "recover") {
        setNoKey(true);
        setRecovering(true);
      } else {
        setError(message(err));
      }
      setShake((n) => n + 1);
    } finally {
      setPin("");
      setBusy(false);
    }
  };
  const shown = waiting ? waitText(waitLeft, "PINs") : error;

  if (recovering) return <Recover noKey={noKey} onDone={onDone} onCancel={() => setRecovering(false)} />;
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>ClinicSafeAI is locked</h1>
      {closedFiles > 0 && (
        <p>{closedFiles === 1 ? "The file that was open was closed. Add it" : `The ${closedFiles} files that were open were closed. Add them`} again after you unlock.</p>
      )}
      {noKey && (
        <div className="banner warn" role="status">
          {NO_KEY_PIN}
          {onMac(window.navigator) && <p>{NO_KEY_ON_MAC}</p>}
        </div>
      )}
      <PinField label="PIN" value={pin} onChange={(v) => { setPin(v); if (error) setError(null); }}
        autoComplete="current-password" autoFocus shake={shake} invalid={Boolean(shown)} />
      {shown && <div className="banner stop" role="alert">{shown}</div>}
      <button className="primary wide" type="submit" disabled={busy || waiting || !pin} aria-busy={busy}>{busy ? <><Spinner />Unlocking…</> : "Unlock"}</button>
      <button type="button" className="link" onClick={() => setRecovering(true)}>Forgot your PIN, or new computer?</button>
    </form>
  );
}

function Recover({ onDone, onCancel, noKey = false }: {
  onDone: (status: VaultStatus) => void; onCancel: () => void; noKey?: boolean;
}) {
  const [passphrase, setPassphrase] = useState("");
  const [help, setHelp] = useState(false);
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);

  const [waitUntil, setWaitUntil] = useState<number | null>(null);
  const waitLeft = useCountdown(waitUntil);
  const waiting = waitUntil !== null && waitLeft > 0;
  // QA-030: Recover stays off until the passphrase has its eight groups of four and the two PINs
  // are valid and the same. Dashes, spaces and letter case in the passphrase do not matter.
  const groups = passphraseCount(passphrase);
  const valid = groups === PASSPHRASE_CHARACTERS && pin.length >= PIN_MIN && pin.length <= PIN_MAX && again === pin;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!valid || waiting) return;
    setBusy(true);
    try {
      onDone(await api.vault.recover(passphrase.trim(), pin));
    } catch (err) {
      if (err instanceof ApiError && err.code === "recovery_locked" && err.retryAfter) {
        setWaitUntil(Date.now() + err.retryAfter * 1000);      // QA-028: five wrong passphrases start a wait
      } else {
        setError(message(err));
      }
      setShake((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };
  const shown = waiting ? waitText(waitLeft, "recovery passphrases") : error;

  const [lenText, lenTone] = lengthNote(pin);
  const [matchText, matchTone] = matchNote(pin, again);
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Use your recovery passphrase</h1>
      {noKey && (
        <div className="banner warn" role="status">
          {NO_KEY_RECOVER}
          {onMac(window.navigator) && <p>{NO_KEY_ON_MAC} To try that, choose Back and enter your PIN.</p>}
        </div>
      )}
      <PinField label="Recovery passphrase" value={passphrase} onChange={(v) => { setPassphrase(v); if (error) setError(null); }}
        autoComplete="off" autoFocus shake={shake} invalid={Boolean(shown)} note={passphrase && groups !== PASSPHRASE_CHARACTERS ? passphraseNote(passphrase) : null} />
      <PinField label={`New PIN (${PIN_MIN} or more characters)`} value={pin} onChange={setPin} autoComplete="new-password"
        note={lenText} noteTone={lenTone} />
      <PinField label="Enter the new PIN again" value={again} onChange={setAgain} autoComplete="new-password"
        note={matchText} noteTone={matchTone} invalid={matchTone === "warn"} />
      {shown && <div className="banner stop" role="alert">{shown}</div>}
      <div className="pair">
        <button className="primary" type="submit" disabled={busy || waiting || !valid} aria-busy={busy}>{busy ? <><Spinner />Recovering…</> : "Recover"}</button>
        <button type="button" onClick={onCancel}>Back</button>
      </div>
      <button type="button" className="link" aria-expanded={help} onClick={() => setHelp((h) => !h)}>I don’t have the passphrase</button>
      {help && (
        <div className="gate-help" role="note">
          {WITHOUT_PASSPHRASE.map((line) => <p key={line}>{line}</p>)}
        </div>
      )}
    </form>
  );
}

/** R7.4: the PIN, how long names are kept, and one patient's records; below the parts in `before`. */
export function Settings({ status, onChange, before, version }: {
  status: VaultStatus; onChange: (s: VaultStatus) => void; before?: ReactNode; version?: string;
}) {
  const { t } = useT();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [days, setDays] = useState(String(status.retention_days ?? ""));
  const [patient, setPatient] = useState("");
  const [patientPin, setPatientPin] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const focusAfter = useFocusReturn(busy);
  // QA-033: the result of an action is shown where it was started, so it is in view.
  type Place = "pin" | "days" | "patient";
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
      setSaid({ place, text: message(e), ok: false });
    } finally {
      setBusy(false);
    }
  };
  const result = (place: Place) => said?.place === place && (
    <p className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</p>
  );

  const saveDays = () => run("days", async () => {
    const n = validDays(days);
    if (n === null) throw new ApiError(DAYS_HELP, "invalid_retention", 422);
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
    onChange(await api.vault.changePin(current, next));
    setCurrent("");
    setNext("");
    return "Your PIN was changed.";
  });

  return (
    <div className="page settings">
      <h1>{t("nav.settings")}</h1>
      {before}

      <section className="group">
        <h2>{t("set.names")}</h2>
        <Setting name="PIN">
          <form onSubmit={(e) => { e.preventDefault(); void changePin(); }}>
            <label className="field">{t("set.pin.current")}
              <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
            </label>
            <label className="field">{t("set.pin.new")}
              <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
            </label>
            <button type="submit" disabled={busy || !current || !next}>{t("set.pin.change")}</button>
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
