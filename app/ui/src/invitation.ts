// What a manager gives a new person: everything their computer needs, as text a person can read and the app can
// take back (R1.3, D-65). It works once and for three days, like the first sign-in code in it.

export interface Invitation {
  /** One address or several of the same server, with commas between: they are tried in turn. */
  address: string;
  checkCode: string;
  login: string;
  startCode: string;
}

export interface InvitationWords { title: string; address: string; check: string; login: string; start: string }

const CODE = "[0-9A-Z]{4}(?:-[0-9A-Z]{4}){3}";
const PORT = 8443;

/** The addresses other computers try: the server's name and the first of its numbers. */
export function addressLine(addresses: string[], port: number): string {
  const numbers = addresses.filter((a) => /^[\d.]+$/.test(a));
  const names = addresses.filter((a) => !numbers.includes(a));
  return [...names.slice(0, 1), ...numbers.slice(0, 1)].map((a) => (port === PORT ? a : `${a}:${port}`)).join(", ");
}

export function writeInvitation(invitation: Invitation, words: InvitationWords): string {
  return [words.title, `${words.address}: ${invitation.address}`, `${words.check}: ${invitation.checkCode}`,
    `${words.login}: ${invitation.login}`, `${words.start}: ${invitation.startCode}`].join("\n");
}

const SHAPE = new RegExp(
  `[:：]\\s*([^\\s:：,][^\\s,]*(?:,\\s*[^\\s,]+){0,4})\\s+[^:：]*[:：]\\s*(${CODE})\\s+[^:：]*[:：]\\s*(\\S+)\\s+[^:：]*[:：]\\s*(${CODE})(?![0-9A-Z-])`, "i");

/** An invitation in a text that was pasted, in any language and also when a mail program joined its lines; null when
 * there is none. */
export function readInvitation(text: string): Invitation | null {
  const found = SHAPE.exec(text);
  if (!found) return null;
  return { address: found[1], checkCode: found[2].toUpperCase(), login: found[3], startCode: found[4].toUpperCase() };
}
