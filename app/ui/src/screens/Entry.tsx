import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { api, ApiError } from "../api.ts";
import { Passphrase } from "../components/Passphrase.tsx";
import { PinField } from "../components/PinField.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { useT } from "../i18n.ts";
import {
  DAYS_MAX, PASSPHRASE_CHARACTERS, PASSWORD_MAX, PASSWORD_MIN, PIN_MAX, PIN_MIN, afterRefusal, firstForm, lengthNote, matchNote,
  onMac, passphraseCount, passphraseNote, passwordReady, pinReady, said, validDays, waitText, type Form,
} from "../signin.ts";
import type { VaultStatus } from "../types.ts";

// The way into the saved names of this computer (R7.3, R7.5, F-08): first set-up, the password when the app starts, the PIN
// after a lock, the recovery passphrase. What is typed lives in component state only while the form is open.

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

/** One form: its button while it works, what it was told, and the wait after wrong tries (QA-029), which is shown as soon as it
 * starts and when the app is opened again while it runs. */
function useEntry(waitSeconds?: number) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);
  const [until, setUntil] = useState<number | null>(waitSeconds ? Date.now() + waitSeconds * 1000 : null);
  const left = useCountdown(until);
  const run = async (e: FormEvent, work: () => Promise<void>, onRefusal?: (next: "recover" | "password", text: string) => void) => {
    e.preventDefault();
    if (busy || left > 0) return;
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (err) {
      const next = err instanceof ApiError ? afterRefusal(err.code, err.retryAfter) : "message";
      if (next === "wait" && err instanceof ApiError) setUntil(Date.now() + (err.retryAfter ?? 0) * 1000);
      else if ((next === "recover" || next === "password") && onRefusal) onRefusal(next, said(err, t));
      else setError(said(err, t));
      setShake((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };
  return { busy, waiting: left > 0, told: left > 0 ? waitText(left, t) : error, setError, shake, run };
}

const Told = ({ text }: { text: string | null }) => (text ? <div className="banner stop" role="alert">{text}</div> : null);

function Go({ busy, ready, working, children, wide = true }: {
  busy: boolean; ready: boolean; working: string; children: ReactNode; wide?: boolean;
}) {
  return (
    <button className={`primary${wide ? " wide" : ""}`} type="submit" disabled={busy || !ready} aria-busy={busy}>
      {busy ? <><Spinner />{working}</> : children}
    </button>
  );
}

function NewPassword({ password, again, onPassword, onAgain, autoFocus, shake, invalid }: {
  password: string; again: string; onPassword: (v: string) => void; onAgain: (v: string) => void;
  autoFocus?: boolean; shake?: number; invalid?: boolean;
}) {
  const { t } = useT();
  const [text, tone] = lengthNote(password, PASSWORD_MIN, PASSWORD_MAX, t);
  const [match, matchTone] = matchNote(password, again, t);
  return (
    <>
      <PinField label={t("gate.password.new")} value={password} onChange={onPassword} autoComplete="new-password" autoFocus={autoFocus}
        note={text} noteTone={tone} shake={shake} invalid={invalid} />
      <PinField label={t("gate.password.again")} value={again} onChange={onAgain} autoComplete="new-password"
        note={match} noteTone={matchTone} invalid={matchTone === "warn"} />
    </>
  );
}

function NewPin({ pin, onPin, autoFocus, shake }: { pin: string; onPin: (v: string) => void; autoFocus?: boolean; shake?: number }) {
  const { t } = useT();
  const [text, tone] = lengthNote(pin, PIN_MIN, PIN_MAX, t);
  return <PinField label={t("gate.pin.new")} value={pin} onChange={onPin} autoComplete="new-password" autoFocus={autoFocus}
    note={text} noteTone={tone} shake={shake} />;
}

/** First run: a password, then the PIN and how long names are kept, then the recovery passphrase. */
export function Setup({ onDone }: { onDone: (status: VaultStatus) => void }) {
  const { t } = useT();
  const [step, setStep] = useState<"password" | "pin">("password");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [pin, setPin] = useState("");
  const [days, setDays] = useState("365");
  const [made, setMade] = useState<{ passphrase: string; status: VaultStatus } | null>(null);
  const form = useEntry();

  if (made) {
    return <Passphrase passphrase={made.passphrase} title={t("gate.saved.title")} onDone={() => onDone(made.status)}>{t("gate.saved.body")}</Passphrase>;
  }
  if (step === "password") {
    return (
      <form className="gate-form" onSubmit={(e) => { e.preventDefault(); if (passwordReady(password, again)) { form.setError(null); setStep("pin"); } }}>
        <h1>{t("gate.setup")}</h1>
        <p>{t("gate.setup.lead")}</p>
        <NewPassword password={password} again={again} onPassword={setPassword} onAgain={setAgain} autoFocus shake={form.shake}
          invalid={Boolean(form.told)} />
        <Told text={form.told} />
        <Go busy={false} ready={passwordReady(password, again)} working="">{t("gate.continue")}</Go>
      </form>
    );
  }
  const submit = (e: FormEvent) => form.run(e, async () => {
    const keep = validDays(days);
    if (keep === null) throw new ApiError(t("gate.days.help", { max: DAYS_MAX }), "invalid_retention", 422);
    try {
      const out = await api.vault.setup(password, pin, keep);
      setPassword("");
      setAgain("");
      setPin("");
      setMade({ passphrase: out.recovery_passphrase, status: out.vault });
    } catch (err) {
      if (err instanceof ApiError && err.code === "invalid_password") setStep("password");       // it is said where it can be changed
      throw err;
    }
  });
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>{t("gate.setup")}</h1>
      <p>{t("gate.pin.lead")}</p>
      <NewPin pin={pin} onPin={setPin} autoFocus shake={form.shake} />
      <label className="field">
        {t("gate.days")}
        <input type="number" min={1} max={DAYS_MAX} step={1} value={days} onChange={(e) => setDays(e.target.value)} />
      </label>
      <Told text={form.told} />
      <div className="pair">
        <Go busy={form.busy} ready={pinReady(pin)} working={t("gate.setup.busy")} wide={false}>{t("gate.setup.go")}</Go>
        <button type="button" disabled={form.busy} onClick={() => setStep("password")}>{t("gate.back")}</button>
      </div>
    </form>
  );
}

/** The lock screen: the form that fits what this computer knows, and the others one click away. */
export function Entry({ status, closedFiles = 0, onStatus }: {
  status: VaultStatus; closedFiles?: number; onStatus: (status: VaultStatus) => void;
}) {
  const { t } = useT();
  const [form, setForm] = useState<Form>(() => firstForm(status));
  const [noKey, setNoKey] = useState(status.recovery_needed === true);
  const [told, setTold] = useState<string | null>(null);
  useEffect(() => {                                        // the PIN of an earlier version was accepted, or its time is over
    if (status.choose_password) setForm("choose");
    else setForm((f) => (f === "choose" ? firstForm(status) : f));
  }, [status]);
  const go = (next: Form, text: string | null = null) => { setTold(text); setForm(next); };
  const refused = (next: "recover" | "password", text: string) => {
    if (next === "recover") setNoKey(true);
    go(next, next === "password" ? text : null);
  };
  // A computer without the key: on a Mac the PIN of an earlier version can still bring it (its window is answered this time).
  const back = () => go(noKey ? (onMac(window.navigator) ? "pin" : "password") : firstForm(status));
  const closed = closedFiles > 0 && <p>{closedFiles === 1 ? t("gate.closed.one") : t("gate.closed.many", { n: closedFiles })}</p>;
  const notice = noKey && (
    <div className="banner warn" role="status">
      {t("gate.nokey.again")}
      {form === "pin" && onMac(window.navigator) && <p>{t("gate.nokey.mac")}</p>}
    </div>
  );
  if (form === "choose") return <ChoosePassword onDone={onStatus} />;
  if (form === "recover") return <Recover noKey={noKey} onDone={onStatus} onCancel={back} />;
  if (form === "pin") {
    return <PinForm notice={<>{closed}{notice}</>} wait={status.wait_seconds} onDone={onStatus} onRefusal={refused}
      onPassword={status.unlock_with !== "earlier_pin" ? () => go("password") : undefined} onForgot={() => go("recover")} />;
  }
  return <PasswordForm notice={<>{closed}{notice}</>} told={told} wait={status.unlock_with === "password" ? status.wait_seconds : undefined}
    onDone={onStatus} onRefusal={refused} onForgot={() => go("recover")} />;
}

function PasswordForm({ notice, told, wait, onDone, onRefusal, onForgot }: {
  notice: ReactNode; told: string | null; wait?: number; onDone: (status: VaultStatus) => void;
  onRefusal: (next: "recover" | "password", text: string) => void; onForgot: () => void;
}) {
  const { t } = useT();
  const [password, setPassword] = useState("");
  const form = useEntry(wait);
  const submit = (e: FormEvent) => form.run(e, async () => {
    try {
      onDone(await api.vault.signIn(password));
    } finally {
      setPassword("");
    }
  }, onRefusal);
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>{t("gate.signin")}</h1>
      {notice}
      {told && !form.told && <div className="banner warn" role="status">{told}</div>}
      <PinField label={t("gate.password")} value={password} onChange={(v) => { setPassword(v); form.setError(null); }}
        autoComplete="current-password" autoFocus shake={form.shake} invalid={Boolean(form.told)} />
      <Told text={form.told} />
      <Go busy={form.busy} ready={!form.waiting && Boolean(password)} working={t("gate.signin.busy")}>{t("gate.signin")}</Go>
      <button type="button" className="link" onClick={onForgot}>{t("gate.signin.forgot")}</button>
    </form>
  );
}

function PinForm({ notice, wait, onDone, onRefusal, onPassword, onForgot }: {
  notice: ReactNode; wait?: number; onDone: (status: VaultStatus) => void;
  onRefusal: (next: "recover" | "password", text: string) => void; onPassword?: () => void; onForgot: () => void;
}) {
  const { t } = useT();
  const [pin, setPin] = useState("");
  const form = useEntry(wait);
  const submit = (e: FormEvent) => form.run(e, async () => {
    try {
      onDone(await api.vault.unlock(pin));
    } finally {
      setPin("");
    }
  }, onRefusal);
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>{t("gate.locked")}</h1>
      {notice}
      <PinField label="PIN" value={pin} onChange={(v) => { setPin(v); form.setError(null); }}
        autoComplete="current-password" autoFocus shake={form.shake} invalid={Boolean(form.told)} />
      <Told text={form.told} />
      <Go busy={form.busy} ready={!form.waiting && Boolean(pin)} working={t("gate.locked.busy")}>{t("gate.locked.go")}</Go>
      {onPassword ? <button type="button" className="link" onClick={onPassword}>{t("gate.locked.password")}</button>
        : <button type="button" className="link" onClick={onForgot}>{t("gate.locked.forgot")}</button>}
    </form>
  );
}

/** After an update from 1.7.1 or earlier: the PIN was accepted, and the app goes on once there is a password. */
function ChoosePassword({ onDone }: { onDone: (status: VaultStatus) => void }) {
  const { t } = useT();
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const form = useEntry();
  const submit = (e: FormEvent) => form.run(e, async () => onDone(await api.vault.choosePassword(password)));
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>{t("gate.choose")}</h1>
      <p>{t("gate.choose.lead")}</p>
      <NewPassword password={password} again={again} onPassword={(v) => { setPassword(v); form.setError(null); }} onAgain={setAgain}
        autoFocus shake={form.shake} invalid={Boolean(form.told)} />
      <Told text={form.told} />
      <Go busy={form.busy} ready={passwordReady(password, again)} working={t("gate.signin.busy")}>{t("gate.continue")}</Go>
    </form>
  );
}

function Recover({ onDone, onCancel, noKey }: { onDone: (status: VaultStatus) => void; onCancel: () => void; noKey: boolean }) {
  const { t } = useT();
  const [passphrase, setPassphrase] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [pin, setPin] = useState("");
  const [help, setHelp] = useState(false);
  const form = useEntry();
  // QA-030: Recover stays off until the passphrase has its eight groups of four and the password and PIN will do.
  const ready = passphraseCount(passphrase) === PASSPHRASE_CHARACTERS && passwordReady(password, again) && pinReady(pin);
  const submit = (e: FormEvent) => form.run(e, async () => onDone(await api.vault.recover(passphrase.trim(), password, pin)));
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>{t("gate.recover")}</h1>
      {noKey && (
        <div className="banner warn" role="status">
          {t("gate.nokey")}
          {onMac(window.navigator) && <p>{t("gate.nokey.mac")} {t("gate.nokey.mac.back")}</p>}
        </div>
      )}
      <PinField label={t("gate.recover.field")} value={passphrase} onChange={(v) => { setPassphrase(v); form.setError(null); }}
        autoComplete="off" autoFocus shake={form.shake} invalid={Boolean(form.told)} note={passphraseNote(passphrase, t)} />
      <NewPassword password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
      <NewPin pin={pin} onPin={setPin} />
      <Told text={form.told} />
      <div className="pair">
        <Go busy={form.busy} ready={!form.waiting && ready} working={t("gate.recover.busy")} wide={false}>{t("gate.recover.go")}</Go>
        <button type="button" onClick={onCancel}>{t("gate.back")}</button>
      </div>
      <button type="button" className="link" aria-expanded={help} onClick={() => setHelp((h) => !h)}>{t("gate.recover.without")}</button>
      {help && <div className="gate-help" role="note"><p>{t("gate.recover.what")}</p><p>{t("gate.recover.none")}</p></div>}
    </form>
  );
}
