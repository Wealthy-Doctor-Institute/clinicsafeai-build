import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

type Props = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: "current-password" | "new-password" | "off";
  autoFocus?: boolean;
  invalid?: boolean;
  /** A line under the field: how many characters are left, whether two PINs match. */
  note?: ReactNode;
  noteTone?: "ok" | "warn" | "muted";
  /** Each new value replays the shake that answers a refused PIN, and puts the cursor back in the field. */
  shake?: number;
};

/** A PIN or passphrase field: a Show button, a Caps Lock warning and a line of feedback under it.
 * The label stays a <label> whose text begins with `label`, as the tests and the window check find it. */
export function PinField({ label, value, onChange, autoComplete, autoFocus, invalid, note, noteTone = "muted", shake = 0 }: Props) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [shown, setShown] = useState(false);
  const [caps, setCaps] = useState(false);
  const [shaking, setShaking] = useState(false);
  useEffect(() => {
    if (!shake) return;
    setShaking(false);
    const frame = requestAnimationFrame(() => setShaking(true));   // a new frame, so the animation restarts
    input.current?.focus();
    return () => cancelAnimationFrame(frame);
  }, [shake]);
  const watchCaps = (e: KeyboardEvent<HTMLInputElement>) => setCaps(e.getModifierState?.("CapsLock") ?? false);
  return (
    <div className={`pin-field${invalid ? " invalid" : ""}`}>
      <label htmlFor={id}>{label}</label>
      <div className={`pin-box${shaking ? " shake" : ""}`} onAnimationEnd={() => setShaking(false)}>
        <input ref={input} id={id} type={shown ? "text" : "password"} autoComplete={autoComplete} autoFocus={autoFocus}
          spellCheck={false} autoCapitalize="off" value={value} aria-invalid={invalid || undefined}
          aria-describedby={note ? `${id}-note` : undefined}
          onChange={(e) => onChange(e.target.value)} onKeyDown={watchCaps} onKeyUp={watchCaps} onBlur={() => setCaps(false)} />
        <button type="button" className="reveal" aria-pressed={shown} aria-controls={id} onClick={() => setShown((s) => !s)}>
          {shown ? "Hide" : "Show"}
        </button>
      </div>
      {caps && <p className="field-note warn">Caps Lock is on.</p>}
      {note && <p id={`${id}-note`} className={`field-note ${noteTone}`} aria-live="polite">{note}</p>}
    </div>
  );
}
