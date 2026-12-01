import { useEffect, useState } from "react";

import type { Family } from "../labels.ts";

/** The sign-in screens' one moving part: an invented visit note, set like the documents on the review
 * screen, whose identifiers turn into codes one after another, in the review screen's colours. It shows
 * what ClinicSafeAI does before anything is opened. Every name and number here is made up. */

type Piece = string | { was: string; code: string; family: Family };

const LINES: Piece[][] = [
  ["Patient: ", { was: "Rosa Delgado", code: "[PATIENT-7K3Q9F]", family: "name" }, "   MRN ", { was: "7731904", code: "[MRN-Z957CC]", family: "id" }],
  ["Seen on ", { was: "March 14, 2026", code: "[DATE]", family: "date" }, " by ", { was: "Dr. Alan Ng", code: "[DOCTOR-H2M8LT]", family: "name" }, "."],
  ["Gout flare in the left first toe, improving on colchicine."],
  ["Call back on ", { was: "(217) 555-0143", code: "[PHONE-4QX7RB]", family: "contact" }, " if pain returns."],
];

const COUNT = LINES.flat().filter((p) => typeof p !== "string").length;
const FIRST_MS = 700;
const EACH_MS = 420;

function reducedMotion(): boolean {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

export function SheetDemo() {
  const [done, setDone] = useState(() => (reducedMotion() ? COUNT : 0));
  useEffect(() => {
    if (done >= COUNT) return;
    const timer = window.setTimeout(() => setDone((n) => n + 1), done === 0 ? FIRST_MS : EACH_MS);
    return () => window.clearTimeout(timer);
  }, [done]);

  let index = 0;
  return (
    <figure className="sheet-demo" aria-label="An invented visit note: its names, dates and numbers are replaced with codes">
      <div className="sheet" aria-hidden="true">
        <p className="sheet-title">Visit note</p>
        {LINES.map((line, i) => (
          <p key={i}>
            {line.map((piece, j) => {
              if (typeof piece === "string") return <span key={j}>{piece}</span>;
              const swapped = index++ < done;
              return (
                <span key={j} className={`ph f-${piece.family}${swapped ? " done" : ""}`}>
                  <span className="was">{piece.was}</span>
                  <span className="code">{piece.code}</span>
                </span>
              );
            })}
          </p>
        ))}
      </div>
      <figcaption>
        <span className={`tally-line${done >= COUNT ? " shown" : ""}`}>{COUNT} details replaced.</span>{" "}
        The version you share has codes; the real details stay on this computer, encrypted.
      </figcaption>
    </figure>
  );
}
