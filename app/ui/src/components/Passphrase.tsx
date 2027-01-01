import { useState, type ReactNode } from "react";

import { useT } from "../i18n.ts";

/** A recovery passphrase, shown once and copied by hand, and Continue once the person says it is stored. */
export function Passphrase({ passphrase, title, children, onDone }: {
  passphrase: string; title: string; children: ReactNode; onDone: () => void;
}) {
  const { t } = useT();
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
      <p className="muted">{t("gate.saved.letters")}</p>
      <label className="check">
        <input type="checkbox" checked={stored} onChange={(e) => setStored(e.target.checked)} />
        {t("gate.saved.stored")}
      </label>
      <button className="primary wide" disabled={!stored} onClick={onDone}>{t("gate.continue")}</button>
    </div>
  );
}
