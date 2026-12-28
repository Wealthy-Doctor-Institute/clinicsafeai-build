import { useMemo } from "react";

import { type Key, useT } from "../i18n.ts";
import { familyCounts } from "../labels.ts";
import type { OpenFile } from "../screens/Home.tsx";
import { taskState, taskTone } from "../tasks.ts";
import type { HistoryRecord } from "../types.ts";
import { FileIcon } from "./Icon.tsx";
import { Spectrum } from "./Spectrum.tsx";

interface Props {
  items: HistoryRecord[];
  files?: OpenFile[];
  onFile?: (jobId: string) => void;
  onHistory: (taskId?: string) => void;
}

/** The last files. One that is still open carries its name, which is known to this screen only. */
export function LastFiles({ items, files = [], onFile, onHistory }: Props) {
  const { t, language } = useT();
  const when = useMemo(() => new Intl.DateTimeFormat(language, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }), [language]);
  return (
    <section className="panel last-files" aria-labelledby="last-files">
      <header><h2 id="last-files">{t("dash.recent")}</h2><button className="link" onClick={() => onHistory()}>{t("dash.recent.all")}</button></header>
      <table className="data rows">
        <thead><tr><th>{t("dash.file")}</th><th>{t("history.col.created")}</th><th className="num">{t("history.col.found")}</th>
          <th className="grow"><span className="sr">{t("history.col.types")}</span></th><th>{t("history.col.state")}</th></tr></thead>
        <tbody>
          {items.map((r) => {
            const file = files.find((f) => f.job.task_id === r.task_id);
            const open = file !== undefined;
            const name = file && !file.pasted ? file.fileName : t(`source.${r.source}` as Key);
            const go = () => (file && !file.refused && onFile ? onFile(file.job.job_id) : onHistory(r.task_id));
            return (
              <tr key={r.task_id} onClick={go}>
                <td><button className="link with-icon" onClick={(e) => { e.stopPropagation(); go(); }}><FileIcon source={r.source} size={18} /><span className="file">{name}</span></button></td>
                <td>{when.format(new Date(r.created_at))}</td>
                <td className="num figures">{r.entities.toLocaleString(language)}</td>
                <td className="grow">{r.entities > 0 && <Spectrum counts={familyCounts(r.by_category)} />}</td>
                <td><span className={`badge ${taskTone(r, open)}`}>{t(taskState(r, open))}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
