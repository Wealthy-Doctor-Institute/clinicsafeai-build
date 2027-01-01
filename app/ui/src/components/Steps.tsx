import type { ReactNode } from "react";

import { type Key, useT } from "../i18n.ts";
import type { Family } from "../labels.ts";

/** One detail in the invented line, marked as the review screen marks it. */
const Mark = ({ as, children }: { as: Family | "ask" | "code"; children: ReactNode }) => (
  <mark className={as === "ask" || as === "code" ? as : `f-${as}`}>{children}</mark>
);

/** The way of a file, on the main page: the same invented line at each step, as it looks there. Without `onRestore` the last
 * step is somebody else's: this person's sign-in does not show names. */
export function Steps({ onRestore }: { onRestore?: () => void }) {
  const { t } = useT();
  const steps: { title: Key; slip: ReactNode; then?: ReactNode }[] = [
    { title: "steps.add", slip: <>Rosa Delgado, born 03/14/1961, asked Will about her claim.</> },
    { title: "steps.check", then: t("steps.check.how"),
      slip: <><Mark as="name">Rosa Delgado</Mark>, born <Mark as="date">03/14/1961</Mark>, asked <Mark as="ask">Will</Mark> about her claim.</> },
    { title: "steps.share", then: t("steps.share.how"),
      slip: <><Mark as="code">[PATIENT-7K3Q9F]</Mark>, born 1961, asked <Mark as="code">[PERSON-H2M8LT]</Mark> about her claim.</> },
    { title: "steps.back", then: onRestore && <button className="link" onClick={onRestore}>{t("nav.restore")}</button>,
      slip: <>The claim of <Mark as="name">Rosa Delgado</Mark> was denied for a missing code.</> },
  ];
  return (
    <ol className="way" aria-label={t("steps.title")}>
      {steps.map((s, i) => (
        <li key={s.title}>
          <span className="n" aria-hidden="true">{i + 1}</span>
          <div className="what"><h2>{t(s.title)}</h2>{s.then && <p>{s.then}</p>}</div>
          <p className="slip" lang="en" aria-hidden="true">{s.slip}</p>
        </li>
      ))}
    </ol>
  );
}
