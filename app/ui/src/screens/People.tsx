import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { api, ApiError } from "../api.ts";
import { activityKey, gathered, ROLES, rolesAfter, useClinic, type Activity as Entry, type ActivityLog, type ClinicStatus, type Person, type Role } from "../clinic.ts";
import { copyText } from "../clipboard.ts";
import { Icon } from "../components/Icon.tsx";
import { Spinner } from "../components/Spinner.tsx";
import { useFocusReturn } from "../hooks.ts";
import { useT, type Key, type T } from "../i18n.ts";
import { addressLine, writeInvitation } from "../invitation.ts";

const message = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** What a person may do, each with what it means: the choice and its explanation stand together. */
function RoleChoices({ roles, onChange, disabled = false }: { roles: Role[]; onChange: (roles: Role[]) => void; disabled?: boolean }) {
  const { t } = useT();
  return (
    <fieldset className="roles" disabled={disabled}>
      <legend className="sr">{t("people.may")}</legend>
      {ROLES.map((role) => (
        <div key={role}>
          <label className="check">
            <input type="checkbox" checked={roles.includes(role)} aria-describedby={`role-${role}`}
              onChange={(e) => onChange(e.target.checked ? ROLES.filter((r) => r === role || roles.includes(r)) : roles.filter((r) => r !== role))} />
            {t(`role.${role}` as Key)}
          </label>
          <p id={`role-${role}`} className="muted">{t(`role.${role}.how` as Key)}</p>
        </div>
      ))}
    </fieldset>
  );
}

/** What a new person needs to get in, shown once: a text to send or print, which the app on their computer reads
 * (D-65). A person who only has a new phone or password uses the first sign-in code in it. */
function Invited({ person, code, status, onDone }: { person: Person; code: string; status: ClinicStatus | null; onDone: () => void }) {
  const { t } = useT();
  const [copied, setCopied] = useState<boolean | null>(null);
  const lines: [string, string][] = [
    ...(status ? [[t("invite.address"), addressLine(status.addresses, status.port)], [t("invite.check"), status.check_code]] as [string, string][] : []),
    [t("invite.login"), person.login], [t("invite.start"), code]];
  const copy = async () => setCopied(await copyText(writeInvitation(
    { address: lines[0][1], checkCode: status?.check_code ?? "", login: person.login, startCode: code },
    { title: t("invite.title", { name: person.name }), address: t("invite.address"), check: t("invite.check"), login: t("invite.login"), start: t("invite.start") })));
  return (
    <div className="column start-code" role="status">
      <h2>{t("invite.title", { name: person.name })}</h2>
      <dl className="invitation">
        {lines.map(([name, value], i) => <div key={name}><dt>{name}</dt><dd className={i === lines.length - 1 ? "passphrase" : ""}>{value}</dd></div>)}
      </dl>
      <p>{t(person.last_sign_in ? "invite.again" : "invite.how")}</p>
      {status && <button className="primary" autoFocus onClick={() => void copy()}>{t("invite.copy")}</button>}
      {copied !== null && <p className={`banner ${copied ? "ok" : "stop"}`}>{t(copied ? "invite.copied" : "invite.notcopied")}</p>}
      <button autoFocus={!status} onClick={onDone}>{t("people.code.done")}</button>
    </div>
  );
}

function AddPerson({ onAdded, onCancel }: { onAdded: (person: Person, code: string) => void; onCancel: () => void }) {
  const { t } = useT();
  const [name, setName] = useState("");
  const [login, setLogin] = useState("");
  const [roles, setRoles] = useState<Role[]>(["check", "restore"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const { account, start_code } = await api.people.add(login, name, roles);
      onAdded(account, start_code);
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  };
  return (
    <form className="column" onSubmit={submit}>
      <h2>{t("people.add")}</h2>
      <label className="field">{t("people.name")}<input value={name} autoFocus maxLength={80} autoComplete="off" onChange={(e) => setName(e.target.value)} /></label>
      <label className="field">{t("people.login")}
        <input value={login} maxLength={40} placeholder="omar.diaz" autoComplete="off" autoCapitalize="off" spellCheck={false} onChange={(e) => setLogin(e.target.value)} />
      </label>
      <RoleChoices roles={roles} onChange={setRoles} />
      {error && <p className="banner stop" role="alert">{error}</p>}
      <div className="pair">
        <button className="primary" type="submit" disabled={busy || !name.trim() || !login.trim() || roles.length === 0}>{t("people.add")}</button>
        <button type="button" onClick={onCancel}>{t("people.cancel")}</button>
      </div>
    </form>
  );
}

/** R1.3: who may sign in, and what each may do. */
export function People({ onMyself }: { onMyself: () => void }) {
  const { t, language } = useT();
  const me = useClinic()?.user.account_id;
  const [people, setPeople] = useState<Person[] | null>(null);
  const [status, setStatus] = useState<ClinicStatus | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [code, setCode] = useState<{ person: Person; code: string } | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const focusAfter = useFocusReturn(busy);
  const when = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }), [language]);

  useEffect(() => { api.clinic.status().then(setStatus, () => undefined); }, []);
  const load = useCallback(async () => {
    try {
      setPeople((await api.people.list()).items);
    } catch (e) {
      setError(message(e));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const run = async (work: () => Promise<unknown>) => {
    if (busy) return;
    focusAfter();
    setBusy(true);
    setError(null);
    setConfirm(false);
    try {
      await work();
    } catch (e) {
      setError(message(e));
    }
    await load();                                       // also after a refusal: another manager may have changed the list
    setBusy(false);
  };
  // Nobody takes the place of a person who was picked and is gone: the next press would stop somebody else's sign-in.
  const current = people?.find((p) => p.account_id === selected) ?? (selected === null ? people?.[0] : null) ?? null;
  const pick = (id: string) => { setSelected(id); setAdding(false); setCode(null); setConfirm(false); setError(null); };
  const day = useMemo(() => new Intl.DateTimeFormat(language, { year: "numeric", month: "short", day: "numeric" }), [language]);
  const having = (role: Role) => (people ?? []).filter((p) => p.active && p.roles.includes(role)).length;
  const seen = (p: Person) => (!p.active ? <span className="badge stop">{t("people.stopped")}</span>
    : p.waiting ? <span className="badge">{t("people.waiting")}</span>
      : p.last_sign_in ? when.format(new Date(p.last_sign_in)) : "");

  const side = () => {
    if (code) return <Invited person={code.person} code={code.code} status={status} onDone={() => setCode(null)} />;
    if (adding) {
      return <AddPerson onCancel={() => setAdding(false)}
        onAdded={(person, start) => { setAdding(false); setSelected(person.account_id); setCode({ person, code: start }); void load(); }} />;
    }
    if (!current) return null;
    const mine = current.account_id === me;
    return (
      <div className="column">
        <div><h2>{current.name}</h2><p className="muted">{current.login}</p>
          <p className="muted">{t("people.since", { day: day.format(new Date(current.created_at)) })}</p></div>
        <RoleChoices roles={current.roles} disabled={busy}
          onChange={(ticked) => (ticked.length ? void run(async () => {
            const now = (await api.people.list()).items.find((p) => p.account_id === current.account_id);
            const roles = rolesAfter(now?.roles ?? current.roles, current.roles, ticked);
            if (!roles.length) throw new ApiError(t("people.norole"), "invalid_account", 422);
            await api.people.change(current.account_id, { roles });
            if (mine) onMyself();
          }) : setError(t("people.norole")))} />
        {!mine && (
          <div className="column">
            {/* A stopped person's code would be refused: first they are allowed again. */}
            {current.active && <button disabled={busy} onClick={() => void run(async () => {
              const out = await api.people.reset(current.account_id);
              setCode({ person: out.account, code: out.start_code });
            })}>{t("people.reset")}</button>}
            <button disabled={busy} onClick={() => void run(() => api.people.change(current.account_id, { active: !current.active }))}>
              {t(current.active ? "people.stop" : "people.allow")}</button>
            {confirm ? (
              <div className="column" role="alertdialog" aria-label={t("people.remove")}>
                <p>{t("people.remove.confirm", { name: current.name })}</p>
                <div className="pair">
                  <button className="danger" autoFocus onClick={() => void run(() => api.people.remove(current.account_id))}>{t("people.remove")}</button>
                  <button onClick={() => setConfirm(false)}>{t("people.cancel")}</button>
                </div>
              </div>
            ) : <button className="quiet" disabled={busy} onClick={() => setConfirm(true)}>{t("people.remove")}</button>}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="page full people">
      <div className="titlebar">
        <h1>{t("people.title")}</h1>
        <button className="primary" disabled={adding} onClick={() => { setAdding(true); setCode(null); setError(null); }}><Icon name="plus" />{t("people.add")}</button>
      </div>
      {error && <p className="banner stop" role="alert">{error}</p>}
      {status?.public_network && <p className="banner warn" role="alert">{t("server.public")}</p>}
      <div className="split">
        <div className="tablewrap">
          {people === null ? !error && <p className="loading empty" role="status"><Spinner />{t("history.loading")}</p> : (
            <table className="data rows">
              <thead>
                <tr>
                  <th>{t("people.name")}</th>
                  {ROLES.map((role) => {
                    const n = having(role);
                    return <th key={role} className="right" title={t(n === 1 ? "people.one" : "people.count", { n })}>{t(`role.${role}` as Key)}{" "}<span className="figures">{n}</span></th>;
                  })}
                  <th>{t("people.seen")}</th>
                </tr>
              </thead>
              <tbody>
                {people.map((p) => (
                  <tr key={p.account_id} tabIndex={0} className={!adding && current?.account_id === p.account_id ? "on" : ""} onClick={() => pick(p.account_id)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(p.account_id); } }}>
                    <td><strong>{p.name}</strong> <span className="login">{p.login}</span></td>
                    {/* A stopped person can do nothing: no tick, as they are not in the count. What they had stands beside the table. */}
                    {ROLES.map((role) => <td key={role} className="right">{p.active && p.roles.includes(role) && <><Icon name="check" /><span className="sr">{t(`role.${role}.short` as Key)}</span></>}</td>)}
                    <td>{seen(p)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <aside className="details">{side()}</aside>
      </div>
    </div>
  );
}

/** What an entry says, with whom it was about. */
function sentence(e: Entry & { times: number }, t: T): string {
  const what = t(activityKey(e.event));
  const about = e.about && e.about !== e.name ? `: ${e.about}` : "";
  return `${what}${about}${e.times > 1 ? ` (${e.times})` : ""}`;
}

/** The activity log (SEC-3): who did what and when. No patient is named in it. */
export function Activity() {
  const { t, language } = useT();
  const [items, setItems] = useState<Entry[] | null>(null);
  const [people, setPeople] = useState<ActivityLog["people"]>([]);
  const [who, setWho] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setItems(null);
    api.clinic.activity(who || undefined).then((a) => { if (live) { setItems(a.items); setPeople(a.people); } }, (e) => { if (live) setError(message(e)); });
    return () => { live = false; };
  }, [who]);
  const when = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }), [language]);
  const lines = useMemo(() => gathered(items ?? []), [items]);
  return (
    <div className="page full log">
      <div className="titlebar">
        <h1>{t("act.title")}</h1>
        <select value={who} aria-label={t("act.who")} onChange={(e) => setWho(e.target.value)}>
          <option value="">{t("act.everyone")}</option>
          {people.map((p) => <option key={p.account_id} value={p.account_id}>{p.name}</option>)}
        </select>
      </div>
      {error && <p className="banner stop" role="alert">{error}</p>}
      <div className="tablewrap">
        {items === null && !error && <p className="loading empty" role="status"><Spinner />{t("history.loading")}</p>}
        {items !== null && lines.length === 0 && <p className="empty muted">{t("act.empty")}</p>}
        {lines.length > 0 && (
          <table className="data">
            <thead><tr><th>{t("shared.col.when")}</th><th>{t("act.who")}</th><th>{t("act.what")}</th></tr></thead>
            <tbody>
              {lines.map((e, i) => (
                <tr key={`${e.ts}-${i}`}>
                  <td className="nowrap">{when.format(new Date(e.ts))}</td>
                  <td>{e.name ?? t(e.user_id === "unknown" ? "act.nobody" : "shared.gone")}</td>
                  <td>{sentence(e, t)}{e.outcome !== "ok" && <span className="badge warn">{t("act.refused")}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
