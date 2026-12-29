import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api.ts";
import { useT } from "../i18n.ts";
import { stepsOf, underWay, type ServerSetup } from "../serverSetup.ts";
import { Icon } from "./Icon.tsx";
import { Spinner } from "./Spinner.tsx";

const FOLLOW_MS = 700;
const MAC = /Mac/.test(navigator.userAgent);
const said = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** The set-up of a server on this computer: how far it is, followed while it runs, and a way to start it. The engine goes on
 * with it when the page is left, so the end is also there for somebody who comes back. `onEnd`: it ended while this page followed it. */
export function useServerSetup(what: "install" | "code", onEnd?: (end: ServerSetup) => void) {
  const [now, setNow] = useState<ServerSetup | null>(null);
  const [error, setError] = useState<string | null>(null);
  const followed = useRef(false);
  const end = useRef(onEnd);
  end.current = onEnd;
  const look = useCallback(() => { api.connection.server().then(setNow, (e) => setError(said(e))); }, []);
  useEffect(look, [look]);
  useEffect(() => {
    if (now === null) return undefined;
    if (!underWay(now)) {
      if (followed.current) end.current?.(now);
      followed.current = false;
      return undefined;
    }
    followed.current = true;
    const timer = window.setInterval(look, FOLLOW_MS);
    return () => window.clearInterval(timer);
  }, [now, look]);
  const start = () => {
    if (underWay(now)) return;
    setError(null);
    api.connection.startServer(what).then(setNow, (e) => setError(said(e)));
  };
  return { now, error, setError, start };
}

/** The button that makes this computer the clinic's server, the steps while it works, and what came of it. It then
 * connects this app to the server by itself (R1.3, D-65). `go`: the words of the button. `again`: there is a server and it is
 * of no use as it is, so that an earlier set-up is not told as ready. `quiet`: another way is the usual one on this screen.
 * `onWorking`: told while the steps are shown. */
export function ServerHere({ go, again = false, quiet = false, onWorking, onJoined }: {
  go: string; again?: boolean; quiet?: boolean; onWorking?: (working: boolean) => void; onJoined: () => void;
}) {
  const { t } = useT();
  const [joining, setJoining] = useState(false);
  const join = (end: ServerSetup) => {
    if (end.state !== "done" || !end.address || !end.check_code || joining) return;
    setJoining(true);
    api.connection.join(end.address, end.check_code).then(() => onJoined(), (e) => setup.setError(said(e))).finally(() => setJoining(false));
  };
  const setup = useServerSetup("install", join);
  const { now, error, start } = setup;
  const working = underWay(now) || joining;
  useEffect(() => {
    onWorking?.(working);
    return () => onWorking?.(false);
  }, [working, onWorking]);

  if (now === null && !error) return <p className="loading" role="status"><Spinner />{t("history.loading")}</p>;
  if (now && !now.available) return <p className="muted">{t("join.notinstalled")}</p>;
  if (now && working) {
    return (
      <div className="server-steps" role="status">
        <ol>
          {stepsOf(now, MAC).map((s) => (
            <li key={s.key} className={s.how}>
              <span className="mark">{s.how === "done" ? <Icon name="check" size={14} /> : s.how === "now" ? <Spinner /> : null}</span>{t(s.key)}
            </li>
          ))}
        </ol>
        {now.state === "asking" && !MAC && <p className="muted">{t("join.asking.how")}</p>}
      </div>
    );
  }
  const stopped = error ?? (now?.state === "failed" ? now.message : now?.state === "declined" ? t("join.declined") : null);
  if (now?.state === "done" && (stopped || !again)) {          // it ended while nobody looked, or this computer left its server
    return (
      <>
        <p className={`banner ${stopped ? "stop" : "ok"}`} role={stopped ? "alert" : "status"}>{stopped ?? t("join.ready")}</p>
        <div className="pair">
          <button className="primary" onClick={() => join(now)}>{t("join.there.go")}</button>
          {stopped && <button onClick={start}>{go}</button>}
        </div>
      </>
    );
  }
  return (
    <>
      {stopped && <p className="banner stop" role="alert">{stopped}</p>}
      <button className={quiet ? undefined : "primary"} onClick={start}>{stopped ? t("join.again") : go}</button>
    </>
  );
}
