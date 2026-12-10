import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { PinField } from "../components/PinField.tsx";
import { Spinner, Working } from "../components/Spinner.tsx";

import { api, ApiError } from "../api.ts";
import { useDelayed, useFocusReturn } from "../hooks.ts";
import { canonicalCode } from "../interaction.ts";
import { daysKept } from "../labels.ts";
import type { VaultStatus } from "../types.ts";

// R7.3, R7.5, spec 9.4: first-run setup, unlock with the PIN, recovery with the passphrase.
// PINs and the passphrase live in component state only while the form is open.

const PIN_MIN = 6;
const PIN_MAX = 64;
const UNLOCKED_PAUSE_MS = 450;   // the "Unlocked" moment before the app opens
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

/** What the line under a new PIN says while it is typed. */
function lengthNote(pin: string): [ReactNode, "ok" | "warn" | "muted"] {
  if (!pin) return [`At least ${PIN_MIN} characters: letters, numbers or both.`, "muted"];
  if (pin.length < PIN_MIN) {
    const left = PIN_MIN - pin.length;
    return [`${left} more character${left === 1 ? "" : "s"}.`, "muted"];
  }
  if (pin.length > PIN_MAX) return [`At most ${PIN_MAX} characters.`, "warn"];
  return ["✓ Long enough.", "ok"];
}

/** What the line under "enter it again" says. */
function matchNote(pin: string, again: string): [ReactNode, "ok" | "warn" | "muted"] | [null, "muted"] {
  if (!again) return [null, "muted"];
  if (again === pin) return ["✓ The PINs match.", "ok"];
  if (again.length >= pin.length) return ["The PINs don't match yet.", "warn"];
  return [null, "muted"];
}

function Steps({ at }: { at: 1 | 2 }) {
  return (
    <ol className="steps" aria-label="Setting up">
      <li className={at === 1 ? "now" : "past"} aria-current={at === 1 ? "step" : undefined}>Choose a PIN</li>
      <li className={at === 2 ? "now" : ""} aria-current={at === 2 ? "step" : undefined}>Save the recovery passphrase</li>
    </ol>
  );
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
      <div className="gate-form step-in">
        <Steps at={2} />
        <h1>Save your recovery passphrase</h1>
        <p>
          If you forget your PIN or move to a new computer, this passphrase is the only way to restore names from
          earlier files. It is shown only now. Write it down and keep it somewhere safe, away from this computer.
        </p>
        <p className="passphrase">
          <span className="rows">
            {groups.map((g, i) => (
              <span key={i} className="pair"><span className="grp">{g}</span>{i < groups.length - 1 && <span className="sep">-</span>}</span>
            ))}
          </span>
        </p>
        <p className="muted small">{groups.length} groups of {groups[0]?.length ?? 4}. There is no letter O, I or L: those are always the digits 0 and 1.</p>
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
      <Steps at={1} />
      <h1>Set up ClinicSafeAI</h1>
      <p className="muted">
        Original names and their codes are kept encrypted on this computer only. Choose a PIN to open them, and how
        long to keep them.
      </p>
      <PinField label={`Choose a PIN (${PIN_MIN} or more characters)`} value={pin} onChange={setPin} autoComplete="new-password"
        autoFocus note={lenText} noteTone={lenTone} shake={shake} invalid={Boolean(error) && pin.length < PIN_MIN} />
      <PinField label="Enter the PIN again" value={again} onChange={setAgain} autoComplete="new-password"
        note={matchText} noteTone={matchTone} invalid={matchTone === "warn"} />
      <label className="block">
        Keep originals and codes for (days)
        <input type="number" min={1} max={DAYS_MAX} step={1} value={days} onChange={(e) => setDays(e.target.value)} />
        <span className="field-note muted">{days === "365" ? "One year. " : ""}After that they are deleted, and names in older answers can no longer be restored.</span>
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
  const [opened, setOpened] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);
  const [recovering, setRecovering] = useState(false);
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
      const unlocked = await api.vault.unlock(pin);
      setOpened(true);
      window.setTimeout(() => onDone(unlocked), UNLOCKED_PAUSE_MS);
    } catch (err) {
      if (err instanceof ApiError && err.code === "pin_locked" && err.retryAfter) {
        setWaitUntil(Date.now() + err.retryAfter * 1000);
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

  if (recovering) return <Recover onDone={onDone} onCancel={() => setRecovering(false)} />;
  return (
    <form className="gate-form" onSubmit={submit}>
      <span className={`lock-mark${opened ? " open" : ""}`} aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28">
          <path className="shackle" d="M8 10V7.5a4 4 0 0 1 8 0V10" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
          <rect x="5" y="10" width="14" height="10" rx="2.2" fill="currentColor" />
          <circle cx="12" cy="15" r="1.5" fill="#fff" />
        </svg>
      </span>
      <h1>ClinicSafeAI is locked</h1>
      <p className="muted">Enter your PIN to open files and restore names.</p>
      {closedFiles > 0 && (
        <p className="muted small">
          {closedFiles === 1 ? "The file that was open was closed" : `The ${closedFiles} files that were open were closed`} when
          ClinicSafeAI locked. Add {closedFiles === 1 ? "it" : "them"} again after you unlock.
        </p>
      )}
      <PinField label="PIN" value={pin} onChange={(v) => { setPin(v); if (error) setError(null); }}
        autoComplete="current-password" autoFocus shake={shake} invalid={Boolean(shown)} />
      {shown && <div className="banner stop" role="alert">{shown}</div>}
      <button className={`primary wide${opened ? " done" : ""}`} type="submit" disabled={busy || opened || waiting || !pin} aria-busy={busy}>
        {opened ? "✓ Unlocked" : busy ? <><Spinner />Unlocking…</> : "Unlock"}
      </button>
      <p><button type="button" className="link" onClick={() => setRecovering(true)}>Forgot your PIN, or new computer?</button></p>
    </form>
  );
}

function Recover({ onDone, onCancel }: { onDone: (status: VaultStatus) => void; onCancel: () => void }) {
  const [passphrase, setPassphrase] = useState("");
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
  const groups = passphrase.replace(/[^0-9A-Za-z]/g, "").length;
  const pinShort = pin.length > 0 && pin.length < PIN_MIN;
  const valid = groups === 32 && pin.length >= PIN_MIN && pin.length <= PIN_MAX && again === pin;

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
    <form className="gate-form step-in" onSubmit={submit}>
      <h1>Use your recovery passphrase</h1>
      <p className="muted">Enter the passphrase you saved at setup, then choose a new PIN.</p>
      <PinField label="Recovery passphrase" value={passphrase} onChange={(v) => { setPassphrase(v); if (error) setError(null); }}
        autoComplete="off" autoFocus shake={shake} invalid={Boolean(shown)}
        note={groups > 0 && groups !== 32 ? `Eight groups of four characters: ${groups} of 32 entered.`
          : "Eight groups of four characters, with or without the dashes."} />
      <PinField label="New PIN" value={pin} onChange={setPin} autoComplete="new-password"
        note={pinShort ? `At least ${PIN_MIN} characters.` : lenText} noteTone={pinShort ? "warn" : lenTone} invalid={pinShort} />
      <PinField label="Enter the new PIN again" value={again} onChange={setAgain} autoComplete="new-password"
        note={matchText} noteTone={matchTone} invalid={matchTone === "warn"} />
      {shown && <div className="banner stop" role="alert">{shown}</div>}
      <div className="actions">
        <button className="primary" type="submit" disabled={busy || waiting || !valid} aria-busy={busy}>{busy ? <><Spinner />Recovering…</> : "Recover"}</button>
        <button type="button" onClick={onCancel}>Back</button>
      </div>
    </form>
  );
}

/** R7.4: change the PIN, the retention period, and delete one patient's records. */
export function Settings({ status, onChange, before, title = "Settings" }: {
  status: VaultStatus; onChange: (s: VaultStatus) => void; before?: ReactNode; title?: string;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [days, setDays] = useState(String(status.retention_days ?? ""));
  const [patient, setPatient] = useState("");
  const [patientPin, setPatientPin] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const focusAfter = useFocusReturn(busy);
  const saving = useDelayed(busy);
  // QA-033: the result of an action is shown in the panel where it was started, so it is in view.
  type Panel = "pin" | "days" | "patient";
  const [said, setSaid] = useState<{ panel: Panel; text: string; ok: boolean } | null>(null);
  // A code typed in lower case, with spaces, or with O for 0 is read as that code, the same way
  // Restore names reads it; the screen says how it was read, so nothing is guessed out of sight.
  const code = canonicalCode(patient);
  const readAs = code !== null && code !== patient.trim() ? code : null;

  const run = async (panel: Panel, work: () => Promise<string>) => {
    focusAfter();
    setBusy(true);
    setSaid(null);
    try {
      setSaid({ panel, text: await work(), ok: true });
    } catch (e) {
      setSaid({ panel, text: message(e), ok: false });
    } finally {
      setBusy(false);
    }
  };
  const result = (panel: Panel) => said?.panel === panel && (
    <div className={`banner ${said.ok ? "ok" : "stop"}`} role={said.ok ? "status" : "alert"}>{said.text}</div>
  );

  return (
    <div className="page narrow settings">
      <h1>{title}</h1>
      {saving && <Working>Saving your change…</Working>}
      {before}

      <section className="card">
        <h3>Change PIN</h3>
        <label className="block">Current PIN<input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></label>
        <label className="block">New PIN (6 or more characters)<input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></label>
        <button className="primary" disabled={busy || !current || !next} onClick={() => run("pin", async () => {
          onChange(await api.vault.changePin(current, next));
          setCurrent("");
          setNext("");
          return "Your PIN was changed.";
        })}>Change PIN</button>
        {result("pin")}
      </section>

      <section className="card">
        <h3>How long to keep records</h3>
        <p className="muted small">Originals and codes not used for this many days are deleted automatically, once a day.</p>
        <label className="block">Days<input type="number" min={1} max={DAYS_MAX} step={1} value={days} onChange={(e) => setDays(e.target.value)} /></label>
        <button className="primary" disabled={busy} onClick={() => run("days", async () => {
          const n = validDays(days);
          if (n === null) throw new ApiError(DAYS_HELP, "invalid_retention", 422);
          const s = await api.vault.retention(n);
          onChange(s);
          return daysKept(s.retention_days ?? n);
        })}>Save</button>
        {result("days")}
      </section>

      <section className="card">
        <h3>Delete one patient's records</h3>
        <p className="muted small">
          Enter the patient's code, for example [PATIENT-7K3Q9F]. The files and codes that belong to this patient are
          deleted from this computer. This cannot be undone.
        </p>
        <label className="block">Patient code<input value={patient} onChange={(e) => { setPatient(e.target.value); setConfirmDelete(false); }} spellCheck={false}
          autoComplete="off" autoCapitalize="characters" aria-describedby={readAs ? "patient-read-as" : undefined} />
          {readAs && <span id="patient-read-as" className="field-note muted" aria-hidden="true">Read as {readAs}.</span>}
        </label>
        <label className="block">PIN<input type="password" autoComplete="current-password" value={patientPin} onChange={(e) => setPatientPin(e.target.value)} /></label>
        <label className="check">
          <input type="checkbox" checked={confirmDelete} onChange={(e) => setConfirmDelete(e.target.checked)} />
          I understand this permanently deletes this patient's stored records.
        </label>
        <button className="danger-btn" disabled={busy || !patient.trim() || !patientPin || !confirmDelete} onClick={() => run("patient", async () => {
          const counts = await api.vault.deletePatient(code ?? patient.trim(), patientPin);
          setPatient("");
          setPatientPin("");
          setConfirmDelete(false);
          return counts.tokens === 0 && counts.documents === 0
            ? "No records were found for that code."
            : `Deleted: ${counts.documents} file record(s) and ${counts.tokens} code(s).`;
        })}>Delete records</button>
        {result("patient")}
      </section>
    </div>
  );
}
