import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "./api.ts";
import { App } from "./App.tsx";
import type { Session } from "./clinic.ts";
import { Gate } from "./components/Gate.tsx";
import { ServerHere } from "./components/ServerHere.tsx";
import type { ScreenName } from "./components/Sidebar.tsx";
import { Spinner } from "./components/Spinner.tsx";
import { useNoStrayDrops } from "./hooks.ts";
import { useT } from "./i18n.ts";
import type { Invitation } from "./invitation.ts";
import { isThisComputer, mayBeRefusedByTheMac } from "./serverSetup.ts";
import { onMac } from "./signin.ts";
import { ClinicPassphrase, ClinicSetup, Connect, SignIn } from "./screens/SignIn.tsx";
import { UseServer } from "./screens/Together.tsx";

const RETRY_MS = 3000;
const LEAVING_MS = 500;

/** The clinic's server does not answer, or has another version. The computer that is the server starts it again or brings it
 * to the app's version itself (D-65); any other one can only wait for it. */
function NoServer({ problem, working, leaving, onWorking, onJoined, onLeave }: {
  problem: ApiError; working: boolean; leaving: boolean; onWorking: (working: boolean) => void; onJoined: () => void; onLeave: () => void;
}) {
  const { t } = useT();
  const [here, setHere] = useState<boolean | null>(null);        // null: not known yet, and nothing is said that may be wrong
  useEffect(() => { api.connection.get().then((c) => setHere(isThisComputer(c)), () => setHere(false)); }, []);
  const other = problem.reasons !== undefined;                  // something answers, and it cannot be taken for the clinic's server
  const silent = problem.code === "clinic_unreachable" && !other;
  return (
    <Gate>
      <h1>{silent ? "The clinic’s server does not answer" : other ? "The clinic’s server could not be recognized" : "Another version is on the server"}</h1>
      {!working && here !== null && <p role="status">{!silent ? problem.message
        : here ? "It runs on this computer, and needs a minute after a restart. If it stays away, start it again here: nothing saved on it is lost."
          : "Check that it is on and that this computer is on the clinic’s network. ClinicSafeAI goes on as soon as it answers."}</p>}
      {here && <ServerHere again go={t(silent || other ? "join.restart" : "join.update")} onWorking={onWorking} onJoined={onJoined} />}
      <div className="gate-links"><button className="link" disabled={leaving} onClick={onLeave}>Work on this computer only</button></div>
      {!working && silent && here === false && <p className="hint">If the server is on and runs Windows: there, open Settings, Network
        &amp; internet, choose the network, and select Private network. On a public network Windows keeps other computers out.</p>}
      {!working && silent && mayBeRefusedByTheMac(problem.code, here, onMac(navigator)) && <p className="hint">If the server is on: in System
        Settings, Privacy &amp; Security, Local Network, this Mac has to allow ClinicSafeAI. It can ask again after an update.</p>}
    </Gate>
  );
}

/** Where the app works (contract 0.16.0, D-62): on this computer, with a PIN, or on the clinic's server, with a
 * sign-in. `connected`: the screen is in the app's own window; a browser on the clinic's network has no launch token. */
export function Place({ connected }: { connected: boolean }) {
  useNoStrayDrops();                                                   // before the app too: the sign-in, the invitation
  const [session, setSession] = useState<Session | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [working, setWorking] = useState(false);                       // the server on this computer is being set up again
  const [leaving, setLeaving] = useState(false);
  const [joining, setJoining] = useState<"either" | "connect" | null>(null);        // both ways to a server, or the one there is
  const [closed, setClosed] = useState(0);
  const [unheard, setUnheard] = useState(false);
  const [invited, setInvited] = useState<Invitation | null>(null);     // the one this computer was just connected with
  const [first, setFirst] = useState<ScreenName | undefined>(undefined);

  const turn = useRef(0);
  const look = useCallback(async () => {
    if (!connected && window.location.protocol === "http:") {     // the clinic's server is always https: a page of this
      setSession({ mode: "computer" });                            // computer's app, opened without its launch token
      return;
    }
    const mine = turn.current;                                   // an answer to a question asked before leaving or joining is not shown
    try {
      const now = await api.session.get();
      if (mine !== turn.current) return;
      setSession(now);
      setProblem(null);
    } catch (e) {
      if (mine !== turn.current) return;
      const problemNow = e instanceof ApiError ? e : null;
      // The clinic's server is off or another version: said as such. Anything else is the app of this computer,
      // which has its own words for an engine that does not answer or a window without its token.
      if (problemNow?.code === "clinic_unreachable" || problemNow?.code === "clinic_other_version") setProblem(problemNow);
      else setSession({ mode: "computer" });
    }
  }, [connected]);
  useEffect(() => { void look(); }, [look]);
  useEffect(() => {
    // While the server on this computer is set up again it goes away and comes back: its steps stay until they have ended.
    if (!leaving && (problem === null || working)) return undefined;
    const timer = window.setInterval(() => void look(), leaving ? LEAVING_MS : RETRY_MS);
    return () => window.clearInterval(timer);
  }, [problem, working, leaving, look]);

  /** The engine leaves at once, and answers only after it has said goodbye to a server that may be gone. */
  const leave = async () => {
    const mine = ++turn.current;
    setLeaving(true);
    await api.connection.leave().catch(() => undefined);
    setLeaving(false);
    if (mine !== turn.current) return;                           // connected again meanwhile
    setProblem(null);
    setSession((s) => (s?.mode === "computer" && !s.lost ? s : null));      // the app of this computer may be in use by now
    await look();
  };

  const joined = useCallback((with_: Invitation | null = null) => {
    turn.current += 1;
    setJoining(null);
    setInvited(with_);
    setProblem(null);
    setSession(null);
    void look();
  }, [look]);

  if (problem) return <NoServer problem={problem} working={working} leaving={leaving} onWorking={setWorking} onJoined={joined} onLeave={() => void leave()} />;
  if (session === null) return <Gate><p className="loading" role="status"><Spinner />Starting…</p></Gate>;
  if (joining) {
    return (
      <Gate demo where="On the clinic’s own network">
        {joining === "either" ? <UseServer onBack={() => setJoining(null)} onJoined={joined} />
          : <Connect onBack={() => setJoining(null)} onJoined={joined} />}
      </Gate>
    );
  }
  if (session.mode === "computer" && session.lost) {            // not the names of this computer without a word
    return (
      <Gate demo where="On the clinic’s own network">
        <p className="banner warn" role="status">This computer can no longer read where the clinic’s server is. Please connect again.</p>
        <Connect onBack={() => void leave()} onJoined={joined} />
      </Gate>
    );
  }
  if (session.mode === "computer") {
    return <App connected={connected} onUseServer={() => setJoining("either")} onConnect={() => setJoining("connect")} onJoined={joined} />;
  }

  const where = session.clinic || "The clinic’s server";
  const onLeave = connected ? () => void leave() : undefined;
  if (session.state === "not_set_up") {
    return <Gate demo where={where}><ClinicSetup installed={connected} onDone={(s) => { setFirst("people"); setSession(s); }} onLeave={onLeave} /></Gate>;
  }
  if (session.state !== "signed_in" || !session.user) {
    return (
      <Gate demo where={where}>
        {closed > 0 && <p className="banner warn" role="status">{closed === 1 ? "The file that was open was" : `The ${closed} files that were open were`} closed.</p>}
        {unheard && <p className="banner warn" role="alert">The clinic’s server did not hear that you signed out. Your sign-in ends by itself
          within 15 minutes. Until then, don’t leave this browser to others.</p>}
        <SignIn session={session} invited={invited} onLeave={onLeave} onDone={(s) => { setClosed(0); setUnheard(false); setInvited(null); setSession(s); }} />
      </Gate>
    );
  }
  if (session.recovery_passphrase) {
    return (
      <Gate demo where={where}>
        <ClinicPassphrase passphrase={session.recovery_passphrase} onDone={() => setSession({ ...session, recovery_passphrase: undefined })} />
      </Gate>
    );
  }
  return (
    <App key={session.user.account_id} connected installed={connected} first={first} clinic={{ user: session.user, name: session.clinic ?? "" }}
      onMyself={setSession}
      onSignedOut={(open, heard) => { setClosed(open); setUnheard(!heard && !connected); setSession({ mode: "clinic", state: "signed_out", clinic: session.clinic }); }} />
  );
}
