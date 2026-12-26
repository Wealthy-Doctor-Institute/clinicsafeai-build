// Sign-in when the saved names are on this computer and the way into them is not (D-52, contract
// 0.11.0): what the lock screen opens on, where a refused Unlock leads, and what the screens say.
// Small rules and fixed texts with no DOM and no React, so each is tested on its own (signin.test.ts).
import type { VaultStatus } from "./types.ts";

/** Letters and digits of a recovery passphrase: eight groups of four. */
export const PASSPHRASE_CHARACTERS = 32;

/** True when the lock screen opens on the recovery form: the names are saved here, but this computer
 * holds no key or PIN for them, so no PIN can open them (a new computer or profile, or a key the
 * computer did not hand over). */
export function recoveryFirst(status: VaultStatus | undefined): boolean {
  return status?.state === "locked" && status.recovery_needed === true;
}

/** Where a refused Unlock leads: the recovery form, the wait after five wrong PINs, or the message
 * the engine gave. */
export function afterUnlockRefusal(code: string | undefined, retryAfter?: number): "recover" | "wait" | "message" {
  if (code === "recovery_needed") return "recover";
  if (code === "pin_locked" && retryAfter) return "wait";
  return "message";
}

/** The letters and digits typed into the passphrase field. Dashes, spaces and case do not matter. */
export function passphraseCount(text: string): number {
  return text.replace(/[^0-9A-Za-z]/g, "").length;
}

/** The line under the passphrase field. While the count is off it also says what the passphrase is
 * not: a PIN or the computer's password typed there is the usual reason. */
export function passphraseNote(text: string): string {
  const count = passphraseCount(text);
  if (count === 0 || count === PASSPHRASE_CHARACTERS) return "Eight groups of four characters, with or without the dashes.";
  return `Eight groups of four characters: ${count} of ${PASSPHRASE_CHARACTERS} entered. It is not your PIN or this computer's password.`;
}

/** True on a Mac, where the computer itself may ask for a password before it hands over the key. */
export function onMac(nav: { platform?: string; userAgent?: string } | undefined): boolean {
  return /mac/i.test(`${nav?.platform ?? ""} ${nav?.userAgent ?? ""}`);
}

/** On the recovery form, when it opened because no PIN can open the saved names. */
export const NO_KEY_RECOVER =
  "This computer does not have the key to your saved names, so your PIN cannot open them. This happens on a new " +
  "computer, after a change to your computer account, or when the computer did not pass the key on. " +
  "Your recovery passphrase opens them.";

/** On the PIN form, after Back from that recovery form. */
export const NO_KEY_PIN =
  "Your PIN could not open the saved names on this computer. You can try it once more, or use your recovery passphrase.";

/** Added on a Mac, in both places. */
export const NO_KEY_ON_MAC =
  "On a Mac: if a window asks for a password after you choose Unlock, type the password you use to log in to this " +
  "Mac, then choose Allow. It can ask up to three times.";

/** Behind "I don’t have the passphrase". */
export const WITHOUT_PASSPHRASE = [
  "The recovery passphrase is the code of eight groups of four characters that ClinicSafeAI showed once, when it " +
  "was set up on this computer. It is not your PIN, and not the password of this computer.",
  "Without it, the names saved on this computer cannot be opened again. ClinicSafeAI can then be set up from the " +
  "start: names in answers to files you shared before can no longer be restored. The install guide explains how, " +
  "under “Starting again”.",
];
