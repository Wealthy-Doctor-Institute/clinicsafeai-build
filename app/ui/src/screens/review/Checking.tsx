import { Scan } from "../../components/Scan.tsx";
import { Spinner } from "../../components/Spinner.tsx";
import { useDelayed } from "../../hooks.ts";
import type { Job } from "../../types.ts";

const LONG_MS = 60_000;

/** A file that is still being checked: how far it is, and two ways on. The automatic lock stops a check
 * (SEC-7), which matters for a long file only: the line about it comes once the check has run a minute. */
export function Checking({ job, fileName, starting, silent, onLeave, onStop }: {
  job: Job; fileName: string; silent: string | null; starting: boolean; onLeave: () => void; onStop: () => void;       // starting: the models are still loading
}) {
  const { done = 0, total = 0, queued = 0 } = job.progress ?? {};
  const share = total ? Math.round((done / total) * 100) : 0;
  const long = useDelayed(queued === 0, LONG_MS);
  return (
    <div className="checking">
      <Scan share={queued ? 0 : share} sheet={job.source_type === "xlsx" || job.source_type === "csv"} />
      <div className="progress-card" role="status" aria-live="polite">
        <h1>{fileName}</h1>
        <p className="now">{queued ? `Waiting: ${queued === 1 ? "1 file" : `${queued} files`} first` : total ? `Checking ${share}%` : starting ? "Getting ready" : "Reading"}<Spinner /></p>
        <div className="bar" aria-hidden="true"><span style={{ width: `${queued ? 0 : Math.max(3, share)}%` }} /></div>
        {silent && <p className="banner warn">{silent}</p>}
        {long && !silent && <p className="muted">ClinicSafeAI locks after 15 minutes without use, and that stops the check.</p>}
        <div className="actions">
          <button onClick={onLeave}>Check another file meanwhile</button>
          <button className="quiet discard" onClick={onStop}>Stop and discard</button>
        </div>
      </div>
    </div>
  );
}
