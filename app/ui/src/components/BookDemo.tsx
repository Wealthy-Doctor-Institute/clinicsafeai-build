import { useEffect, useState, type CSSProperties } from "react";

import { useT } from "../i18n.ts";
import type { Family } from "../labels.ts";

/** An invented workbook in the drop area: a highlighter passes over it once and the columns that name a
 * person turn into codes, in the colours of the review screen. Every value is made up. */

type Column = { name: string; family?: Family; was: string[]; now?: string[] };
const COLUMNS: Column[] = [
  { name: "patient_name", family: "name", was: ["Rosa Delgado", "Theo Lindgren", "Amara Osei", "Milo Castellan", "Ines Marchetti", "Oskar Brandt", "Lena Okafor"],
    now: ["PATIENT-7K3Q9F", "PATIENT-H2M8LT", "PATIENT-Q4X7RB", "PATIENT-9TZ2WD", "PATIENT-C6V1NP", "PATIENT-F8J5KY", "PATIENT-3WD9HM"] },
  { name: "dob", family: "date", was: ["1961-03-14", "1978-11-02", "1949-07-29", "1990-01-17", "1983-05-06", "1957-09-23", "2004-12-30"],
    now: ["1961", "1978", "1949", "1990", "1983", "1957", "2004"] },
  { name: "mrn", family: "id", was: ["4482913", "7731904", "1190387", "6620415", "5539021", "8804176", "3307752"],
    now: ["MRN-Z957CC", "MRN-M3R6HQ", "MRN-B8W2TG", "MRN-V1N7XE", "MRN-D4Q9SA", "MRN-L5F3JU", "MRN-K2T8PB"] },
  { name: "phone", family: "contact", was: ["(217) 555-0143", "(217) 555-0188", "(419) 555-0182", "(419) 555-0117", "(217) 555-0121", "(419) 555-0150", "(217) 555-0166"],
    now: ["PHONE-4QX7RB", "PHONE-T2K9MW", "PHONE-R7H1ZC", "PHONE-E3P8VN", "PHONE-A6Y4GD", "PHONE-U9B5LF", "PHONE-S1C6WX"] },
  { name: "status", was: ["Paid", "Denied", "Paid", "Open", "Paid", "Appealed"] },
  { name: "charges", was: ["120.00", "2,410.00", "46.80", "310.25", "88.10", "1,204.00", "975.50"] },
  { name: "balance", was: ["0.00", "482.00", "12.50", "0.00", "204.00"] },
  { name: "payer", was: ["Medicare", "Aetna", "Cigna", "Medicare", "United", "Self pay", "Aetna"] },
];
const PEOPLE = [0, 1, 2, 0, 3, 4, 1, 5, 6, 2, 3, 0, 5, 4, 6, 1, 2, 5];      // who each row is about
const START_MS = 500;
let played = false;                // once for each time the app is opened: a second visit finds it done

export function BookDemo() {
  const { t } = useT();
  const [done, setDone] = useState(played);
  useEffect(() => {
    if (done) return undefined;
    const timer = window.setTimeout(() => { played = true; setDone(true); }, START_MS);
    return () => window.clearTimeout(timer);
  }, [done]);
  return (
    <figure className={`book${done ? " done" : ""}`} aria-hidden="true">
      <table>
        <thead><tr><th />{COLUMNS.map((c, i) => <th key={c.name}>{String.fromCharCode(65 + i)}</th>)}</tr></thead>
        <tbody>
          <tr className="names"><th>1</th>{COLUMNS.map((c) => <td key={c.name}>{c.name}</td>)}</tr>
          {PEOPLE.map((who, r) => (
            <tr key={r}>
              <th>{r + 2}</th>
              {COLUMNS.map((c, i) => (
                <td key={c.name}>
                  {c.now ? (
                    <span className={`swap f-${c.family}`} style={{ "--at": i * 5 + r } as CSSProperties}>
                      <span className="was">{c.was[who]}</span><span className="now">{c.family === "date" ? c.now[who] : `[${c.now[who]}]`}</span>
                    </span>
                  ) : c.was[r % c.was.length]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="book-tabs"><span className="on">Claims</span><span>Payments</span><span>Denials</span><em>{t("new.example")}</em></p>
    </figure>
  );
}
