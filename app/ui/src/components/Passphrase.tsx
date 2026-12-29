import { useState, type ReactNode } from "react";

/** A recovery passphrase, shown once and copied by hand, and Continue once the person says it is stored. */
export function Passphrase({ passphrase, title, children, onDone }: {
  passphrase: string; title: string; children: ReactNode; onDone: () => void;
}) {
  const [stored, setStored] = useState(false);
  const groups = passphrase.split("-");
  return (
    <div className="gate-form">
      <h1>{title}</h1>
      <p>{children}</p>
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
      <button className="primary wide" disabled={!stored} onClick={onDone}>Continue</button>
    </div>
  );
}
