import type { ReactNode } from "react";

import { useT } from "../i18n.ts";

/** One line of Settings: its name on the left, its control on the right. `note` is for what a person must
 * know before they use it, such as what is deleted. */
export function Setting({ name, note, id, children }: { name: string; note?: ReactNode; id?: string; children: ReactNode }) {
  return (
    <div className="setting">
      <div>{id ? <label htmlFor={id}>{name}</label> : <h3>{name}</h3>}{note && <p className="muted">{note}</p>}</div>
      <div className="control">{children}</div>
    </div>
  );
}

/** A number of days with its own Save button, which is offered once the number is another one. */
export function DaysSetting({ children, ...field }: DaysProps & { children?: ReactNode }) {
  return <Setting name={field.name}><DaysField {...field} />{children}</Setting>;
}

interface DaysProps {
  name: string; value: string; saved: string; max: number; busy: boolean; onChange: (days: string) => void; onSave: () => void;
}

export function DaysField({ name, value, saved, max, busy, onChange, onSave }: DaysProps) {
  const { t } = useT();
  return (
    <form className="days" onSubmit={(e) => { e.preventDefault(); onSave(); }}>
      <input type="number" aria-label={name} min={1} max={max} step={1} value={value} onChange={(e) => onChange(e.target.value)} />
      <span>{t(value.trim() === "1" ? "set.day" : "set.days")}</span>
      <button type="submit" disabled={busy || value === saved}>{t("set.save")}</button>
    </form>
  );
}
