// Signing in on this computer (R7.3, R7.5, D-52, F-08): which form opens, where a refusal leads, and what is said. Small
// rules with no DOM and no React, so each is tested on its own (signin.test.ts).
import type { Key, T } from "./i18n.ts";
import type { VaultStatus } from "./types.ts";

export const PASSWORD_MIN = 10, PASSWORD_MAX = 128;
export const PIN_MIN = 6, PIN_MAX = 64;
export const DAYS_MAX = 3650;           // contract 0.6.0 RetentionDays
/** Letters and digits of a recovery passphrase: eight groups of four. */
export const PASSPHRASE_CHARACTERS = 32;

export type Form = "password" | "pin" | "choose" | "recover";

/** The form the lock screen opens on. The recovery form, when this computer holds no way to the saved names (a new computer
 * or profile, or a key the computer did not hand over): nothing else can open them. */
export function firstForm(status: VaultStatus): Form {
  if (status.choose_password) return "choose";
  if (status.recovery_needed) return "recover";
  return status.unlock_with === "pin" || status.unlock_with === "earlier_pin" ? "pin" : "password";
}

/** Where a refused try leads: another form, the wait after wrong tries, or the message alone. */
export function afterRefusal(code: string | undefined, retryAfter?: number): "recover" | "password" | "wait" | "message" {
  if (code === "recovery_needed") return "recover";
  if (code === "password_needed") return "password";
  if (/^(pin|password|recovery)_locked$/.test(code ?? "") && retryAfter) return "wait";
  return "message";
}

const SAID: Record<string, Key> = {
  wrong_password: "gate.no.password", wrong_pin: "gate.no.pin", password_needed: "gate.no.more", recovery_failed: "gate.no.passphrase",
  invalid_password: "gate.no.easy.password", invalid_pin: "gate.no.easy.pin", vault_damaged: "gate.no.damaged",
  vault_other_version: "gate.no.version", key_store_unavailable: "gate.no.answer",
};

/** A refusal in the language of the screen; the engine's own words where there is no text for it. */
export function said(e: unknown, t: T): string {
  const { code, message, retryAfter } = (e ?? {}) as { code?: string; message?: string; retryAfter?: number };
  if (afterRefusal(code, retryAfter) === "wait") return waitText(retryAfter as number, t);
  return code ? (SAID[code] ? t(SAID[code]) : message ?? t("gate.error")) : t("gate.error");
}

export function waitText(seconds: number, t: T): string {
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  return minutes === 1 ? t("gate.wait.one") : t("gate.wait", { n: minutes });
}

export type Note = [text: string | null, tone: "ok" | "warn" | "muted"];

/** The line under a new password or PIN: nothing until a character is typed. */
export function lengthNote(text: string, least: number, most: number, t: T): Note {
  if (text && text.length < least) return [t("gate.more", { n: least - text.length }), "muted"];
  return text.length > most ? [t("gate.most", { n: most }), "warn"] : [null, "muted"];
}

/** The line under "enter it again". */
export function matchNote(text: string, again: string, t: T): Note {
  if (again && again === text) return [t("gate.password.same"), "ok"];
  return again && again.length >= text.length ? [t("gate.password.differ"), "warn"] : [null, "muted"];
}

const fits = (text: string, least: number, most: number) => text.length >= least && text.length <= most;
export const passwordReady = (password: string, again: string) => fits(password, PASSWORD_MIN, PASSWORD_MAX) && again === password;
export const pinReady = (pin: string) => fits(pin, PIN_MIN, PIN_MAX);

export function validDays(text: string): number | null {
  const n = Number(text);
  return /^\d+$/.test(text.trim()) && n >= 1 && n <= DAYS_MAX ? n : null;
}

/** The letters and digits typed into the passphrase field. Dashes, spaces and case do not matter. */
export function passphraseCount(text: string): number {
  return text.replace(/[^0-9A-Za-z]/g, "").length;
}

/** The line under the passphrase field while the count is off. It says what the passphrase is not: a PIN or a password typed
 * there is the usual reason. */
export function passphraseNote(text: string, t: T): string | null {
  const count = passphraseCount(text);
  return text && count !== PASSPHRASE_CHARACTERS ? t("gate.recover.count", { n: count, all: PASSPHRASE_CHARACTERS }) : null;
}

/** True on a Mac, where the computer itself may ask for a password before it hands over the key. */
export function onMac(nav: { platform?: string; userAgent?: string } | undefined): boolean {
  return /mac/i.test(`${nav?.platform ?? ""} ${nav?.userAgent ?? ""}`);
}
