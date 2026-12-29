// Making this computer the clinic's server from the app's own screen (R1.3, D-65): what the engine says of it, and the
// steps a person sees, each tested on its own (serverSetup.test.ts).
import type { Key } from "./i18n.ts";

export interface ServerSetup {
  /** False in a copy of the app that is not installed. */
  available: boolean;
  state: "none" | "asking" | "copying" | "starting" | "done" | "declined" | "failed";
  message?: string;
  address?: string;
  check_code?: string;
  /** While the server waits for its first manager. */
  setup_code?: string;
}

const STEPS = ["asking", "copying", "starting"] as const;
const WORDS: Record<(typeof STEPS)[number], Key> = { asking: "join.asking", copying: "join.copying", starting: "join.starting" };

export const underWay = (now: ServerSetup | null) => now !== null && (STEPS as readonly string[]).includes(now.state);

/** The steps in their order, each as done, now or still to come. A Mac asks for no permission. */
export function stepsOf(now: ServerSetup, mac: boolean): { key: Key; how: "done" | "now" | "next" }[] {
  const at = now.state === "done" ? STEPS.length : Math.max(mac ? 1 : 0, STEPS.indexOf(now.state as (typeof STEPS)[number]));
  return STEPS.map((step, i) => ({ key: WORDS[step], how: (i < at ? "done" : i === at ? "now" : "next") as "done" | "now" | "next" }))
    .filter((_, i) => !(mac && i === 0));
}

/** Whether the server the app is joined to runs on this very computer: the engine says it (`here`); one that does not is
 * asked by its address. */
export const isThisComputer = ({ here, address }: { here?: boolean; address?: string }) => here ?? /^(localhost|127\.0\.0\.1)(:|$)/.test(address ?? "");

/** Whether macOS itself may be what keeps the app from its server: from version 15 on it asks before an app may reach another
 * computer of the network, again after an update, and "Don't Allow" looks to the app like a server that is off. */
export const mayBeRefusedByTheMac = (code: string, here: boolean | null, mac: boolean) => mac && here === false && code === "clinic_unreachable";
