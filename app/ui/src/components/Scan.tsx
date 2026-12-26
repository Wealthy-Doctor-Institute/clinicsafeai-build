import type { CSSProperties } from "react";

import type { Family } from "../labels.ts";

/** One line of the drawn page: how long its words are, and which of them turn into a code. */
type Line = [width: number, found?: Family][];
const TEXT: Line[] = [
  [[12], [18, "name"], [9], [14, "id"]], [[9], [13, "date"], [10], [20, "contact"]], [],
  [[22], [14], [30], [12]], [[10], [16, "name"], [24], [18]], [[28], [9], [20]], [],
  [[14], [26], [17, "place"], [12]], [[20], [11], [23], [16]], [[8], [21, "organization"], [30]], [[24], [13]], [],
  [[16], [28], [11], [19]], [[12], [17, "name"], [25], [10]], [[30], [15], [9], [14]], [[18], [22, "contact"], [13]],
];
const SHEET: Line[] = Array.from({ length: 16 }, (_, r): Line => (r === 0 ? [[13], [9], [11], [8], [12], [9]]
  : [[11 + (r * 7) % 6, "name"], [9, "date"], [10 + (r * 5) % 4, "id"], [6 + (r * 3) % 7], [8 + (r * 11) % 5], [5 + (r * 5) % 6]]));

/** A page under the highlighter while its file is checked: the lines read so far are marked, and what
 * would name a person takes the colour of its type. It is drawn from how far the check is and shows
 * nothing of the file. */
export function Scan({ share, sheet }: { share: number; sheet: boolean }) {
  const lines = sheet ? SHEET : TEXT;
  const read = Math.round((share / 100) * lines.length);
  return (
    <div className={`scan${sheet ? " of-cells" : ""}`} aria-hidden="true">
      {lines.map((words, i) => (
        <p key={i} className={i < read ? "read" : i === read ? "reading" : ""}>
          {words.map(([width, found], k) => <span key={k} className={found ? `f-${found}` : ""} style={{ "--w": width } as CSSProperties} />)}
        </p>
      ))}
    </div>
  );
}
