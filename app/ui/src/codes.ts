// Codes in an AI answer (D-63), found on the screen before the names are restored: which there are, and
// afterwards where the real values stand. The engine alone turns a code into a name.
import { ADDABLE, type Family, family } from "./labels.ts";

// An assistant may escape or emphasise a code, write another dash or leave out both brackets (F-21).
// `contracts/codes.py` reads it; this only shows it before that.
const DASH = "[\\s\\\\*`]*[-\\u2010-\\u2015\\u2212][\\s\\\\*`]*";
const BRACKETED = `\\\\?\\[[\\s\\\\*\`_]*([A-Za-z](?:[A-Za-z_]|\\\\_)*)${DASH}[0-9A-Za-z]{6}[\\s\\\\*\`_]*\\]`;
const BARE = `(?<![0-9A-Za-z[])(${ADDABLE.join("|")})${DASH}(?=[A-Z]*[0-9])(?=[0-9]*[A-Z])[0-9A-Z]{6}(?![0-9A-Za-z\\]\\\\])`;
const CODE = new RegExp(`${BRACKETED}|${BARE}`, "g");

/** A stretch of text, or a code in it with the family of its type. */
export type Piece = { text: string; family?: Family };

/** True for a code as it stands in an answer, one that was not turned into a name included. */
export const isCode = (text: string): boolean => text.replace(CODE, "") === "" && text !== "";

/**
 * An answer cut at its codes.
 *
 * Args:
 *   text: The answer as it was pasted.
 *
 * Returns:
 *   Its pieces in order; put together again they are the same text. Only a code has a family.
 */
export function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  let from = 0;
  for (const m of text.matchAll(CODE)) {
    if (m.index > from) out.push({ text: text.slice(from, m.index) });
    out.push({ text: m[0], family: family((m[1] ?? m[2]).replace("\\", "").toUpperCase()) });
    from = m.index + m[0].length;
  }
  if (from < text.length) out.push({ text: text.slice(from) });
  return out;
}

/**
 * Where the real values stand in the restored text.
 *
 * Args:
 *   before: The pieces of the answer.
 *   after: The same answer with the names put back.
 *
 * Returns:
 *   Its pieces, the restored values with their family; the whole text as one piece when the two do not
 *   fit together. Codes with nothing readable between them become one piece.
 */
export function restoredPieces(before: readonly Piece[], after: string): Piece[] {
  const out: Piece[] = [];
  let at = 0;
  let open: Family | undefined;                 // the value that ends where the next plain text starts
  for (const piece of before) {
    if (piece.family) {
      open ??= piece.family;
      continue;
    }
    if (open && !piece.text.trim()) continue;   // only spaces between two codes: one stretch
    const next = open ? after.indexOf(piece.text, at) : at;
    if (next < 0 || !after.startsWith(piece.text, next)) return [{ text: after }];
    if (next > at) out.push({ text: after.slice(at, next), family: open });
    out.push({ text: piece.text });
    at = next + piece.text.length;
    open = undefined;
  }
  if (at < after.length) out.push({ text: after.slice(at), family: open });
  return out;
}
