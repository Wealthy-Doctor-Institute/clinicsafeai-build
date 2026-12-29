import type { ReactNode } from "react";

import { ServerHere } from "../components/ServerHere.tsx";
import { type Key, useT } from "../i18n.ts";
import type { Invitation } from "../invitation.ts";
import { Connect } from "./SignIn.tsx";

/** Who does what with a server, on one invented line: the letter as it leaves one computer, the name and its code on the
 * one that keeps them, and the letter as it opens on another. */
function Map() {
  const { t } = useT();
  const steps: [Key, ReactNode][] = [
    ["join.map.check", <>Dear <mark className="code">[PATIENT-7K3Q9F]</mark></>],
    ["join.map.keep", <><mark className="code">[PATIENT-7K3Q9F]</mark> <mark className="f-name">Rosa Delgado</mark></>],
    ["join.map.find", <>Dear <mark className="f-name">Rosa Delgado</mark></>],
  ];
  return (
    <ol className="clinic-map">
      {steps.map(([key, slip]) => <li key={key}><p className="slip" lang="en" aria-hidden="true">{slip}</p>{t(key)}</li>)}
    </ol>
  );
}

/** One of the two ways to a server: this computer becomes it. */
function BeTheServer({ quiet, onJoined }: { quiet?: boolean; onJoined: () => void }) {
  const { t } = useT();
  return (
    <>
      <h2>{t("join.here")}</h2>
      <p>{t("join.here.how")}</p>
      <ServerHere go={t("join.here.go")} quiet={quiet} onJoined={onJoined} />
    </>
  );
}

/** Both ways before there is a PIN on this computer: a server needs none here. */
export function UseServer({ onBack, onJoined }: { onBack: () => void; onJoined: (invited?: Invitation | null) => void }) {
  return (
    <>
      <Connect onBack={onBack} onJoined={onJoined} />
      <section className="other-way"><BeTheServer quiet onJoined={onJoined} /></section>
    </>
  );
}

/** Shared files and People while the app works for one computer alone (R1.3, D-65): what they are for, and the two ways
 * to have them. `openFiles` will be closed when this computer connects. */
export function Together({ page, openFiles, onConnect, onJoined }: {
  page: "shared" | "people"; openFiles: number; onConnect: () => void; onJoined: () => void;
}) {
  const { t } = useT();
  return (
    <div className="page together">
      <div className="titlebar"><h1>{t(page === "shared" ? "shared.title" : "people.title")}</h1></div>
      <section className="panel">
        <p className="lead">{t(page === "shared" ? "join.shared" : "join.people")}</p>
        <Map />
      </section>
      {openFiles > 0 && <p className="banner warn">{t(openFiles === 1 ? "join.open.one" : "join.open", { n: openFiles })}</p>}
      <div className="ways">
        <section className="panel"><BeTheServer onJoined={onJoined} /></section>
        <section className="panel">
          <h2>{t("join.there")}</h2>
          <p>{t("join.there.how")}</p>
          <button onClick={onConnect}>{t("join.there.go")}</button>
        </section>
      </div>
    </div>
  );
}
