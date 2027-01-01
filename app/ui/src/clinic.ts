// The clinic's server (contract 0.16.0, D-62): what the screen knows of it, and the rules of its screens that
// have no DOM and no React, so each is tested on its own (clinic.test.ts).
import { createContext, useContext } from "react";

import type { Key } from "./i18n.ts";
import type { SourceType } from "./types.ts";

export type Role = "check" | "restore" | "manage";

export interface Person {
  account_id: string;
  login: string;
  name: string;
  roles: Role[];
  active: boolean;
  /** Has not signed in for the first time, or was given a new first sign-in code. */
  waiting: boolean;
  last_sign_in: string | null;
  created_at: string;
}

export interface Session {
  mode: "computer" | "clinic";
  state?: "not_set_up" | "signed_out" | "signed_in";
  clinic?: string;
  user?: Person;
  check?: string;
  /** Once, when the sign-in just set the server up. */
  recovery_passphrase?: string;
  /** This app was joined to a server, and what it kept of it cannot be read. */
  lost?: boolean;
}

/** A first sign-in under way: the picture and the text for the authenticator app. */
export interface Enrolment {
  enrolment: string;
  secret: string;
  picture: string;
}

export interface Connection {
  mode: "computer" | "clinic";
  clinic?: string;
  address?: string;
  /** The server runs on this computer. */
  here?: boolean;
  /** Names are saved on this computer, apart from the clinic's. */
  names_here?: boolean;
  /** What opens them: this computer's password, or the PIN of a version before there was one. */
  names_open_with?: "password" | "earlier_pin";
}

export interface SharedFile {
  file_id: string;
  name: string;
  kind: string;
  source_type: SourceType;
  size: number;
  codes: number;
  made_by: string | null;
  made_at: string;
  /** Real names: empty for a person who may not restore them. */
  patients: string[];
  mine: boolean;
  /** Whether the server still has the file as it was added: never for a person who may not restore names. */
  original: boolean;
}

export interface SharedFiles {
  names: boolean;
  items: SharedFile[];
  /** How many there are: `items` holds the newest 500. */
  total: number;
}

export interface ClinicStatus {
  name: string;
  addresses: string[];
  port: number;
  check_code: string;
  retention_days: number;
  engine_version: string;
  signed_in: number;
  last_backup: string | null;
  models_failed: boolean;
  /** Windows calls the network public whose address the server gives to others: no other computer reaches it. */
  public_network: boolean;
}

export interface Activity {
  ts: string;
  event: string;
  outcome: "ok" | "denied" | "refused" | "error";
  user_id: string;
  name: string | null;
  about: string | null;
  account?: string;
  shared_id?: string;
  file_type?: string;
  reason?: string;
}

export interface ActivityLog {
  items: Activity[];
  /** Everyone the log can name, also people who were removed. */
  people: { account_id: string; name: string; removed: boolean }[];
}

/** Whether a session just read is still this person's: another tab of the browser may have signed in as somebody else. */
export const stillMe = (now: Session, me: Person) => now.state === "signed_in" && now.user?.account_id === me.account_id;

/** Whether a person may do other things now than when the screen was drawn. */
export const rolesChanged = (now: Person, before: Person) => now.roles.join() !== before.roles.join();

/** What a person may do after one tick was changed on a screen that may be old: only what was ticked changes, and what another
 * manager gave or took in the meantime stays. */
export const rolesAfter = (now: Role[], shown: Role[], ticked: Role[]): Role[] =>
  ROLES.filter((role) => (ticked.includes(role) === shown.includes(role) ? now : ticked).includes(role));

/** Whether a call failed only because nothing answered: what was asked goes on without it, and is asked again. */
export const noAnswer = (code: string) => code === "offline" || code === "clinic_unreachable";

/** Who is signed in to the clinic's server; null while the app works on this computer alone. */
export const Clinic = createContext<{ user: Person; name: string } | null>(null);
export const useClinic = () => useContext(Clinic);

export const ROLES: Role[] = ["check", "restore", "manage"];

/** The screens a person has, in the order of the sidebar. Null: the app of one computer, where Shared files and
 * People say how to have them (Together.tsx). */
export function screensFor(roles: Role[] | null): string[] {
  if (roles === null) return ["home", "dashboard", "shared", "history", "restore", "people", "testlab", "settings", "help"];
  const has = (role: Role) => roles.includes(role);
  return [
    ...(has("check") ? ["home", "dashboard"] : []),
    ...(has("check") || has("restore") ? ["shared"] : []),
    ...(has("restore") ? ["restore"] : []),
    ...(has("check") ? ["history"] : []),
    ...(has("manage") ? ["people", "activity"] : []),
    "settings", "help",
  ];
}

/** The file that is picked once the list was read again. It is never another one than the person picked or was shown: a
 * colleague's new file comes first in the list, and one that was taken away leaves nothing picked. Only a search that was
 * just typed goes to its first match. */
export const pickedAfter = (items: SharedFile[], picked: string | null, typed: boolean): string | null =>
  (items.some((f) => f.file_id === picked) ? picked : typed ? items[0]?.file_id ?? null : null);

/** One line for the patients of a file: the first two names, and how many more. */
export function patientsLine(patients: string[]): { shown: string; more: number } {
  return { shown: patients.slice(0, 2).join(", "), more: Math.max(0, patients.length - 2) };
}

/** Six digits, whatever else was typed or pasted with them. */
export const digitsOf = (text: string) => text.replace(/\D/g, "").slice(0, 6);

/** The authenticator secret in groups of four, for typing it by hand. */
export const grouped = (secret: string) => secret.replace(/(.{4})(?=.)/g, "$1 ");

const ACTIVITY: Record<string, Key> = {
  sign_in: "act.sign_in", sign_out: "act.sign_out", first_sign_in: "act.first_sign_in", password_changed: "act.password_changed",
  clinic_setup: "act.clinic_setup", clinic_recover: "act.clinic_recover", recovery_changed: "act.recovery_changed",
  vault_retention: "act.vault_retention", patient_deleted: "act.patient_deleted", account_added: "act.account_added",
  account_changed: "act.account_changed", account_reset: "act.account_reset", account_removed: "act.account_removed",
  shared_files: "act.shared_files", shared_download: "act.shared_download", shared_restore: "act.shared_restore",
  shared_original: "act.shared_original", shared_removed: "act.shared_removed", deidentify: "act.deidentify", job_deleted: "act.job_deleted",
  decision: "act.decision", finding_added: "act.decision", wording_edited: "act.decision", area_added: "act.decision", area_removed: "act.decision",
  approve: "act.approve", approval_withdrawn: "act.approval_withdrawn", download: "act.download", restore: "act.restore",
  word_lists_changed: "act.word_lists_changed", names_brought: "act.names_brought", history_cleared: "act.history_cleared",
  preferences_changed: "act.preferences_changed", audit_report: "act.audit_report",
};

/** What an entry of the activity log says was done. */
export const activityKey = (event: string): Key => ACTIVITY[event] ?? "act.other";

/** Decisions follow each other by the dozen: neighbours by one person that say the same are one line with a count. */
export function gathered(items: Activity[]): (Activity & { times: number })[] {
  const out: (Activity & { times: number })[] = [];
  for (const item of items) {
    const last = out[out.length - 1];
    const same = last && activityKey(last.event) === activityKey(item.event) && last.user_id === item.user_id
      && last.outcome === item.outcome && !item.shared_id && !item.account && last.ts.slice(0, 10) === item.ts.slice(0, 10);
    if (same) last.times += 1;
    else out.push({ ...item, times: 1 });
  }
  return out;
}
