import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { api, ApiError } from "../api.ts";
import { digitsOf, grouped, type Enrolment, type Session } from "../clinic.ts";
import { Passphrase } from "../components/Passphrase.tsx";
import { PinField } from "../components/PinField.tsx";
import { useServerSetup } from "../components/ServerHere.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { readInvitation, type Invitation } from "../invitation.ts";
import { isThisComputer, underWay } from "../serverSetup.ts";

// Clinic server (R1.3, SEC-8, D-62): signing in, the first sign-in with an authenticator app, setting the
// server up, and the way back in for a manager. What is typed lives in component state while the form is open.

const PASSWORD_MIN = 10;

export function waitOr(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Please try again.";
  if (e.code !== "sign_in_wait" || !e.retryAfter) return e.message;
  const minutes = Math.max(1, Math.ceil(e.retryAfter / 60));
  return `Too many wrong tries. Please wait ${minutes} minute${minutes === 1 ? "" : "s"}, then try again.`;
}

/** One form at a time: its errors, its button while it works, and a second press that does nothing. */
function useForm() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shake, setShake] = useState(0);
  const run = async (e: FormEvent, work: () => Promise<void>) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(waitOr(err));
      setShake((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, setError, shake, run };
}

function Field({ label, value, onChange, autoFocus, placeholder }: {
  label: string; value: string; onChange: (v: string) => void; autoFocus?: boolean; placeholder?: string;
}) {
  return (
    <label className="field">
      {label}
      <input value={value} autoFocus={autoFocus} placeholder={placeholder} spellCheck={false} autoComplete="off" autoCapitalize="off"
        onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

function CodeField({ value, onChange, autoFocus }: { value: string; onChange: (v: string) => void; autoFocus?: boolean }) {
  return (
    <label className="field">
      Six digits from your authenticator app
      <input className="digits" inputMode="numeric" autoComplete="one-time-code" value={value} autoFocus={autoFocus}
        onChange={(e) => onChange(digitsOf(e.target.value))} />
    </label>
  );
}

function Go({ busy, ready, children, working }: { busy: boolean; ready: boolean; children: ReactNode; working: string }) {
  return <button className="primary wide" type="submit" disabled={busy || !ready} aria-busy={busy}>{busy ? <><Spinner />{working}</> : children}</button>;
}

function NewPassword({ password, again, onPassword, onAgain }: {
  password: string; again: string; onPassword: (v: string) => void; onAgain: (v: string) => void;
}) {
  const short = password.length > 0 && password.length < PASSWORD_MIN;
  const same = again === password;
  return (
    <>
      <PinField label={`Choose a password (${PASSWORD_MIN} or more characters)`} value={password} onChange={onPassword} autoComplete="new-password"
        note={short ? `${PASSWORD_MIN - password.length} more` : null} />
      <PinField label="Enter the password again" value={again} onChange={onAgain} autoComplete="new-password"
        note={!again ? null : same ? "✓ The passwords match." : again.length >= password.length ? "The passwords don't match yet." : null}
        noteTone={same ? "ok" : "warn"} />
    </>
  );
}

const passwordReady = (password: string, again: string) => password.length >= PASSWORD_MIN && again === password;

/** Sign in, and from there the first sign-in or the way back in for a manager. */
export function SignIn({ session, invited = null, onDone, onLeave }: {
  session: Session; invited?: Invitation | null; onDone: (s: Session) => void; onLeave?: () => void;
}) {
  const [step, setStep] = useState<"sign-in" | "first" | "recover">(invited ? "first" : "sign-in");
  const [login, setLogin] = useState(invited?.login ?? "");
  const [startCode, setStartCode] = useState(invited?.startCode ?? "");
  if (step === "first") {
    return <FirstSignIn login={login} startCode={startCode} onDone={onDone} onBack={() => { setStartCode(""); setStep("sign-in"); }} />;
  }
  if (step === "recover") {
    return <Recover login={login} onBack={() => setStep("sign-in")}
      onCode={(name, code) => { setLogin(name); setStartCode(code); setStep("first"); }} />;
  }
  return <SignInForm clinic={session.clinic ?? ""} login={login} onLogin={setLogin} onDone={onDone} onLeave={onLeave}
    onFirst={() => setStep("first")} onRecover={() => setStep("recover")} />;
}

function SignInForm({ clinic, login, onLogin, onDone, onFirst, onRecover, onLeave }: {
  clinic: string; login: string; onLogin: (v: string) => void; onDone: (s: Session) => void; onFirst: () => void; onRecover: () => void;
  onLeave?: () => void;
}) {
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const form = useForm();
  const submit = (e: FormEvent) => form.run(e, async () => {
    try {
      onDone(await api.session.signIn(login, password, code));
    } finally {
      setPassword("");
      setCode("");
    }
  });
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Sign in to {clinic}</h1>
      <Field label="Login" value={login} onChange={onLogin} autoFocus />
      <PinField label="Password" value={password} onChange={setPassword} autoComplete="current-password" shake={form.shake} />
      <CodeField value={code} onChange={setCode} />
      {form.error && <div className="banner stop" role="alert">{form.error}</div>}
      <Go busy={form.busy} ready={Boolean(login.trim() && password && code.length === 6)} working="Signing in…">Sign in</Go>
      <div className="gate-links">
        <button type="button" className="link" onClick={onFirst}>First time here, or a new phone?</button>
        <button type="button" className="link" onClick={onRecover}>I manage ClinicSafeAI and can’t sign in</button>
        {onLeave && <button type="button" className="link" onClick={onLeave}>Work on this computer only</button>}
      </div>
    </form>
  );
}

/** R1.3: the code from the manager, a password of one's own, then the authenticator app. */
function FirstSignIn({ login: given, startCode: givenCode, onDone, onBack }: {
  login: string; startCode: string; onDone: (s: Session) => void; onBack: () => void;
}) {
  const [login, setLogin] = useState(given);
  const [startCode, setStartCode] = useState(givenCode);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const form = useForm();
  if (enrolment) return <Authenticator enrolment={enrolment} onDone={onDone} onBack={() => setEnrolment(null)} />;
  const submit = (e: FormEvent) => form.run(e, async () => setEnrolment(await api.session.begin(login, startCode, password)));
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Your first sign-in</h1>
      {!givenCode && <p>Whoever manages ClinicSafeAI at your clinic gives you a login and a first sign-in code.</p>}
      <Field label="Login" value={login} onChange={setLogin} autoFocus={!given} />
      <Field label="First sign-in code" value={startCode} onChange={setStartCode} placeholder="XXXX-XXXX-XXXX-XXXX" />
      <NewPassword password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
      {form.error && <div className="banner stop" role="alert">{form.error}</div>}
      <div className="pair">
        <Go busy={form.busy} ready={Boolean(login.trim() && startCode.trim() && passwordReady(password, again))} working="Checking…">Continue</Go>
        <button type="button" onClick={onBack}>Back</button>
      </div>
    </form>
  );
}

/** The authenticator app reads the picture, and its first code ends the sign-in. */
function Authenticator({ enrolment, onDone, onBack }: { enrolment: Enrolment; onDone: (s: Session) => void; onBack: () => void }) {
  const [code, setCode] = useState("");
  const [byHand, setByHand] = useState(false);
  const form = useForm();
  const submit = (e: FormEvent) => form.run(e, async () => {
    try {
      onDone(await api.session.finish(enrolment.enrolment, code));
    } finally {
      setCode("");
    }
  });
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Set up your authenticator app</h1>
      <p>Scan this with an authenticator app on your phone, such as Microsoft Authenticator or Google Authenticator. It shows six
        digits that change every half minute; you type them each time you sign in.</p>
      <div className="qr">
        <img src={enrolment.picture} alt="QR code for the authenticator app" />
        {byHand ? <p className="code">{grouped(enrolment.secret)}</p>
          : <button type="button" className="link" onClick={() => setByHand(true)}>Can’t scan it?</button>}
      </div>
      <CodeField value={code} onChange={setCode} autoFocus />
      {form.error && <div className="banner stop" role="alert">{form.error}</div>}
      <div className="pair">
        <Go busy={form.busy} ready={code.length === 6} working="Checking…">Finish</Go>
        <button type="button" onClick={onBack}>Back</button>
      </div>
    </form>
  );
}

/** The server's own first run: whoever installed it has the set-up code. When this app installed it, the code is
 * filled in (D-65). */
export function ClinicSetup({ installed = false, onDone, onLeave }: { installed?: boolean; onDone: (s: Session) => void; onLeave?: () => void }) {
  const [given, setGiven] = useState(false);
  const [refused, setRefused] = useState<string[]>([]);                  // codes the server did not take: not taken again
  const [aboutCode, setAboutCode] = useState(false);
  const [values, setValues] = useState({ setup_code: "", clinic: "", name: "", login: "" });
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [enrolment, setEnrolment] = useState<Enrolment | null>(null);
  const form = useForm();
  const field = (key: keyof typeof values) => ({ value: values[key], onChange: (v: string) => setValues((all) => ({ ...all, [key]: v })) });
  const take = (setup_code: string | undefined) => {
    if (!setup_code || refused.includes(setup_code)) return;
    setValues((all) => ({ ...all, setup_code }));
    setGiven(true);
    form.setError(null);
  };
  if (enrolment) return <Authenticator enrolment={enrolment} onDone={onDone} onBack={() => setEnrolment(null)} />;
  const submit = (e: FormEvent) => form.run(e, async () => {
    setAboutCode(false);
    try {
      setEnrolment(await api.clinic.setup({ ...values, password }));
    } catch (err) {
      if (err instanceof ApiError && err.code === "setup_refused") {
        setAboutCode(true);
        setRefused((all) => [...all, values.setup_code]);
        if (given) setValues((all) => ({ ...all, setup_code: "" }));
        setGiven(false);
      }
      throw err;
    }
  });
  const told = form.error && <div className="banner stop" role="alert">{form.error}</div>;
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Set up your clinic’s server</h1>
      <p>You will manage it: you add the others afterwards.</p>
      {!given && <Field key={refused.length} label="Set-up code, shown when the server was installed" {...field("setup_code")} autoFocus
        placeholder="XXXX-XXXX-XXXX-XXXX" />}
      {aboutCode && told}
      {installed && !given && <CodeOfThisComputer onCode={take} />}
      <Field label="Name of the clinic" {...field("clinic")} />
      <div className="two">
        <Field label="Your name" {...field("name")} />
        <Field label="Your login" {...field("login")} placeholder="sarah.lee" />
      </div>
      <NewPassword password={password} again={again} onPassword={setPassword} onAgain={setAgain} />
      {!aboutCode && told}
      <Go busy={form.busy} ready={Object.values(values).every((v) => v.trim()) && passwordReady(password, again)} working="Setting up…">Continue</Go>
      {onLeave && <div className="gate-links"><button type="button" className="link" onClick={onLeave}>Work on this computer only</button></div>}
    </form>
  );
}

/** The set-up code of a server on this very computer: known when this app has just installed it, and asked for again with the
 * permission of Windows when the app was closed in between (D-65). */
function CodeOfThisComputer({ onCode }: { onCode: (code: string | undefined) => void }) {
  const [here, setHere] = useState(false);
  const { now, error, start } = useServerSetup("code");
  useEffect(() => { api.connection.get().then((c) => setHere(isThisComputer(c)), () => undefined); }, []);
  const code = now?.setup_code;
  useEffect(() => { if (here) onCode(code); }, [here, code]);           // eslint-disable-line react-hooks/exhaustive-deps -- once for each code
  if (!here || !now?.available) return null;
  const stopped = error ?? (now.state === "failed" ? now.message : null);
  return (
    <>
      {stopped && <div className="banner stop" role="alert">{stopped}</div>}
      <button type="button" disabled={underWay(now)} aria-busy={underWay(now)} onClick={start}>
        {underWay(now) ? <><Spinner />Asking for permission…</> : "Get the code from this computer"}</button>
    </>
  );
}

/** Shown once, when the server has just been set up. */
export function ClinicPassphrase({ passphrase, onDone }: { passphrase: string; onDone: () => void }) {
  return (
    <Passphrase passphrase={passphrase} title="Save the recovery passphrase" onDone={onDone}>
      It opens the clinic’s saved names if the server breaks or no manager can sign in. It is shown only now: write it down and
      keep it in a safe place away from the server.
    </Passphrase>
  );
}

function Recover({ login: given, onCode, onBack }: { login: string; onCode: (login: string, code: string) => void; onBack: () => void }) {
  const [login, setLogin] = useState(given);
  const [passphrase, setPassphrase] = useState("");
  const form = useForm();
  const submit = (e: FormEvent) => form.run(e, async () => onCode(login, (await api.clinic.recover(passphrase, login)).start_code));
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Use the recovery passphrase</h1>
      <p>Another manager can give you a new first sign-in code. If there is none, the clinic’s recovery passphrase does.</p>
      <Field label="Your login" value={login} onChange={setLogin} autoFocus />
      <PinField label="Recovery passphrase" value={passphrase} onChange={setPassphrase} autoComplete="off" shake={form.shake} />
      {form.error && <div className="banner stop" role="alert">{form.error}</div>}
      <div className="pair">
        <Go busy={form.busy} ready={Boolean(login.trim() && passphrase.trim())} working="Checking…">Continue</Go>
        <button type="button" onClick={onBack}>Back</button>
      </div>
    </form>
  );
}

/** Joins this computer's app to the clinic's server (R1.3, SEC-9): with the invitation a new person was given, or with
 * the server's address and check code. */
export function Connect({ onJoined, onBack }: { onJoined: (invited: Invitation | null) => void; onBack: () => void }) {
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const [address, setAddress] = useState("");
  const [code, setCode] = useState("");
  const form = useForm();
  const invited = readInvitation(text);
  const submit = (e: FormEvent) => form.run(e, async () => {
    await api.connection.join(typing ? address : invited?.address ?? "", typing ? code : invited?.checkCode ?? "");
    onJoined(typing ? null : invited);
  });
  const ready = typing ? Boolean(address.trim() && code.trim()) : invited !== null;
  return (
    <form className="gate-form" onSubmit={submit}>
      <h1>Use the clinic’s server</h1>
      {typing ? (
        <>
          <p>Whoever manages the server finds both of these under Settings.</p>
          <Field label="Server address" value={address} onChange={setAddress} autoFocus placeholder="clinic-pc" />
          <Field label="Check code" value={code} onChange={setCode} placeholder="XXXX-XXXX-XXXX-XXXX" />
        </>
      ) : (
        <label className="field">
          Paste the invitation you were given
          <textarea rows={6} value={text} autoFocus spellCheck={false} onChange={(e) => setText(e.target.value)} />
          {text.trim() && <span className={`field-note ${invited ? "ok" : "warn"}`} role="status">
            {invited ? `✓ For ${invited.login}` : "This is not a whole invitation. Copy all of its lines."}</span>}
        </label>
      )}
      {form.error && <div className="banner stop" role="alert">{form.error}</div>}
      <div className="pair">
        <Go busy={form.busy} ready={ready} working="Connecting…">Connect</Go>
        <button type="button" onClick={onBack}>Back</button>
      </div>
      <div className="gate-links">
        <button type="button" className="link" onClick={() => setTyping(!typing)}>
          {typing ? "I have an invitation" : "I have an address and a check code"}</button>
      </div>
    </form>
  );
}
