import { Fragment } from "react";

import { categoryLabel, GATE } from "../labels.ts";
import type { Report } from "../types.ts";

// R6.1: the on-screen report in five parts. Summary variant only: counts, checks and versions,
// no patient detail.

const ACTION: Record<string, string> = {
  tokenized: "Replaced with a code",
  generalized: "Shortened",
  tagged: "Hidden, needs your check",
  kept_permitted: "Kept (allowed by Safe Harbor)",
};
// What "Shortened" means for each kind of item (Safe Harbor B and C).
const SHORTENED: Record<string, string> = {
  DATE: "Shortened to the year",
  AGE: "Shown as 90+",
  ZIP: "First 3 digits kept (000 for small areas)",
};
// Who found an item, in plain words (spec 7.3); the models themselves are listed in part 1.
const FOUND_BY: Record<string, string> = {
  rules: "pattern rules",
  spacy: "language model",
  gliner2: "name model",
  nvidia: "name model",
  openmed: "clinical model",
  schema: "file properties",
  propagation: "same name elsewhere",
  reviewer: "you",
};
const how = (action: string, category: string) =>
  action === "generalized" ? SHORTENED[category] ?? ACTION.generalized : ACTION[action] ?? action;
const foundBy = (detectors: string[]) => [...new Set(detectors.map((d) => FOUND_BY[d] ?? d))].join(", ");
const STATE: Record<string, string> = {
  found_removed: "Found and replaced",
  none_detected: "None found",
  not_checkable_in_text: "Not checkable in text",
};
const RULE: Record<string, string> = {
  dates_to_year: "Dates reduced to the year",
  age_over_89: "Ages over 89 shown as 90+, year withheld",
  zip3_restricted_000: "ZIP codes reduced to 3 digits, 000 for small areas",
  names_joined_across_files: "Names matched to the same person in earlier files, who keep the same code",
};
const pct = (v: number | null) => (v === null ? "-" : `${(v * 100).toFixed(1)}%`);
const when = (s: string | null) => (s ? new Date(s).toLocaleString() : "-");

/** One line of accuracy evidence: how a set of notes with known answers came out. */
function Measured({ name, result }: { name: string; result: Report["accuracy"]["benchmark"] }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{result.source_file
        ? <>{pct(result.strict_recall)} of identifiers found, {pct(result.precision)} precision <span className="muted">({result.dataset})</span></>
        : "Not measured for this engine version"}</dd>
    </>
  );
}

/** The harder figure: notes unlike the ones the rules were made with, so a reader knows what to look for. */
function Unfamiliar({ result }: { result: NonNullable<Report["accuracy"]["benchmark"]["unfamiliar"]> }) {
  return (
    <>
      <dt>Unfamiliar notes</dt>
      <dd>{pct(result.hidden)} hidden, {pct(result.held)} held for your check, {pct(result.visible)} missed,
        {" "}{pct(result.precision)} precision <span className="muted">({result.dataset})</span></dd>
    </>
  );
}

export function ReportView({ report }: { report: Report }) {
  const { document: doc, accuracy: acc, release } = report;
  return (
    <div className="report">
      <section>
        <h3>1. Document and run</h3>
        <dl>
          <dt>File type</dt><dd>{doc.source_type.toUpperCase()}</dd>
          <dt>Text blocks checked</dt><dd>{doc.units}</dd>
          <dt>Hidden parts checked</dt><dd>{doc.hidden_units}{doc.hidden_units > 0 && " (left out of the download)"}</dd>
          <dt>Checked at</dt><dd>{when(doc.processed_at)}</dd>
          <dt>Engine</dt><dd>{doc.engine_version}</dd>
          {doc.models.map((m) => (
            <Fragment key={m.name}><dt>Model</dt><dd>{m.name} <span className="muted">{m.revision.slice(0, 12)}</span></dd></Fragment>
          ))}
        </dl>
      </section>

      <section>
        <h3>2. Identified and replaced</h3>
        {report.identified.length === 0 ? <p className="muted">Nothing identifying was found.</p> : (
          <table className="data">
            <thead><tr><th className="ref">Ref</th><th>Type</th><th className="num">Count</th><th>How</th><th>Found by</th></tr></thead>
            <tbody>
              {report.identified.map((r) => (
                <tr key={`${r.category}-${r.action}`}>
                  <td>{r.safe_harbor_ref ?? "-"}</td><td>{categoryLabel(r.category)}</td><td className="num">{r.count}</td>
                  <td>{how(r.action, r.category)}</td><td className="muted">{foundBy(r.detectors)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {report.rules_applied.length > 0 && <p className="muted">{report.rules_applied.map((r) => RULE[r]).join(". ")}.</p>}
      </section>

      <section>
        <h3>3. Accuracy evidence</h3>
        <dl>
          <Measured name="Benchmark" result={acc.benchmark} />
          {acc.benchmark.unfamiliar && <Unfamiliar result={acc.benchmark.unfamiliar} />}
          <dt>Confidence</dt><dd>Threshold {acc.confidence.threshold.toFixed(2)}; {acc.confidence.low_confidence_count} low-confidence item(s)</dd>
          <dt>Second check</dt><dd>{GATE[acc.verification.status].label}</dd>
          <dt>Your corrections</dt>
          <dd>{acc.reviewer.added} added, {acc.reviewer.removed} removed, {acc.reviewer.kept} kept; agreement {pct(acc.reviewer.agreement)}</dd>
        </dl>
      </section>

      <section>
        <h3>4. Safe Harbor checks</h3>
        <table className="data">
          <thead><tr><th className="ref">Ref</th><th>Identifier</th><th className="num">Count</th><th>Result</th></tr></thead>
          <tbody>
            {report.hipaa_checks.map((c) => (
              <tr key={c.ref} className={c.state === "found_removed" ? "" : "muted"}>
                <td>{c.ref}</td><td>{c.name}</td><td className="num">{c.count}</td><td>{STATE[c.state]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h3>5. Release decision</h3>
        <dl>
          <dt>Release check</dt><dd>{GATE[release.gate].label}</dd>
          <dt>Approved at</dt><dd>{when(release.approved_at)}</dd>
          <dt>Confirmation</dt><dd>{release.attestation ? "Confirmed" : "Not yet confirmed"}</dd>
        </dl>
      </section>
    </div>
  );
}
