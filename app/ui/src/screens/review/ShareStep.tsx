import { useClinic } from "../../clinic.ts";
import { AI_REMINDER, ATTESTATION, reasonWording } from "../../labels.ts";
import type { Job } from "../../types.ts";
import { FORMAT_NAMES, formatsOf, PAGE_FORMATS, PICTURE_FORMATS, TEXT_ONLY } from "./model.ts";

/** Reasons the list of items already shows, one by one. */
const IN_THE_LIST = ["low_confidence", "lowercase_name", "verifier"];

/** The attestation and Approve. While values are left to check, the button says how many and the
 * attestation waits: it can't be given yet. */
export function ApproveStep({ job, left, canApprove, attest, busy, onAttest, onApprove }: {
  job: Job; left: number; canApprove: boolean; attest: boolean; busy: boolean; onAttest: (on: boolean) => void; onApprove: () => void;
}) {
  const reasons = Object.entries(job.gate === "PASS" ? {} : job.gate_reasons ?? {}).filter(([code]) => !left || !IN_THE_LIST.includes(code));
  if (left > 0) {
    return (
      <>
        {reasons.map(([code, n]) => <p key={code} className="banner warn">{reasonWording(code, n)}</p>)}
        <button className="primary wide" disabled>{left} to check before you approve</button>
      </>
    );
  }
  return (
    <>
      {reasons.map(([code, n]) => <p key={code} className="banner warn">{reasonWording(code, n)}</p>)}
      <p className="read-first">Read the version to share first.</p>
      <label className="check attest">
        <input type="checkbox" checked={attest} disabled={!canApprove} onChange={(e) => onAttest(e.target.checked)} />
        {ATTESTATION}
      </label>
      <button className="primary wide" disabled={busy || !canApprove || !attest} onClick={onApprove}>Approve</button>
    </>
  );
}

interface Props {
  job: Job;
  reminded: boolean;
  onReminded: () => void;
  format: string;
  onFormat: (format: string) => void;
  firstLine: boolean;
  onFirstLine: (on: boolean) => void;
  canReadPictures: boolean;
  busy: boolean;
  onDownload: () => void;
  onCopy: () => void;
  onChange: () => void;
}

/** After Approve: the reminder about the AI service, acknowledged for each file (QA-024), then the
 * download. */
export function ShareStep(p: Props) {
  const formats = formatsOf(p.job);
  const clinic = useClinic();
  const short = PICTURE_FORMATS.includes(p.format) ? p.job.page_codes_short ?? 0 : 0;
  return (
    <>
      {!p.reminded ? (
        <>
          <ul className="reminder">{AI_REMINDER.map((line) => <li key={line}>{line}</li>)}</ul>
          <button className="primary wide" data-focus="share" onClick={p.onReminded}>I understand</button>
        </>
      ) : (
        <>
          <select aria-label="Download format" value={p.format} data-focus="share" onChange={(e) => p.onFormat(e.target.value)}>
            {formats.map((f) => (
              <option key={f} value={f} disabled={PAGE_FORMATS.includes(f) && !p.canReadPictures}>{FORMAT_NAMES[f] ?? f}</option>
            ))}
          </select>
          {short > 0 && (
            <p className="banner warn" role="status">
              {short === 1 ? "1 code does" : `${short} codes do`} not fit on the page, so only the type is shown, for
              example [PATIENT], and {short === 1 ? "that name" : "those names"} can't be restored later.
              {formats.some((f) => !PICTURE_FORMATS.includes(f)) &&
                ` The ${formats.includes("pdf") ? "PDF, text and Markdown downloads" : "text and Markdown downloads"} keep every code.`}
            </p>
          )}
          {TEXT_ONLY.includes(p.format) && (
            <label className="check">
              <input type="checkbox" checked={p.firstLine} onChange={(e) => p.onFirstLine(e.target.checked)} />
              Add a first line: “Safe Harbor candidate”, date and version
            </label>
          )}
          <div className="pair">
            <button className="primary" disabled={p.busy} onClick={p.onDownload}>Download for AI</button>
            <button disabled={p.busy} onClick={p.onCopy}>Copy</button>
          </div>
          {clinic && <p className="muted">Everyone at {clinic.name} finds it in Shared files too.</p>}
        </>
      )}
      <button className="link" disabled={p.busy} onClick={p.onChange}
        title="Your decisions stay, and you approve the file again">Change this file</button>
    </>
  );
}
