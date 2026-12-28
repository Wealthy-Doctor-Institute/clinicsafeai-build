import type { ReactNode } from "react";

/** The line icons of the app, one weight and size, in the colour of the words beside them. */
const PATHS = {
  plus: "M8 3v10M3 8h10",
  clock: "M8 4.5V8l2.5 1.5M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.5v2.2h2.2",
  restore: "M3 8h8M8 5l3 3-3 3M13 3v10",
  flask: "M6 2.5h4M6.8 2.5v4L3.2 12a1 1 0 0 0 .9 1.5h7.8a1 1 0 0 0 .9-1.5L9.2 6.5v-4",
  gear: "M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4",
  question: "M6.2 6a1.9 1.9 0 1 1 2.6 1.8c-.5.2-.8.6-.8 1.1v.6M8 11.8v.1M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z",
  computer: "M2.5 2.5h11a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1ZM5 14h6M8 11.5V14",
  lock: "M4 7.5h8a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1ZM5.2 7.5V5.3a2.8 2.8 0 0 1 5.6 0v2.2",
  undo: "M3 6.5h6.2a3.6 3.6 0 0 1 0 7.2H6M5.7 3.6 2.8 6.5l2.9 2.9",
  redo: "M13 6.5H6.8a3.6 3.6 0 0 0 0 7.2H10M10.3 3.6l2.9 2.9-2.9 2.9",
  left: "M9.8 3.5 5.3 8l4.5 4.5",
  right: "M6.2 3.5 10.7 8l-4.5 4.5",
  down: "M3.5 6 8 10.5 12.5 6",
  up: "M3.5 10 8 5.5 12.5 10",
  minus: "M3 8h10",
  list: "M3 4h10M3 8h10M3 12h10",
  search: "M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10ZM10.7 10.7 14 14",
  close: "M4 4l8 8M12 4l-8 8",
  check: "M3.5 8.5 6.5 11.5 12.5 5",
  upload: "M8 10.5V2.8M4.8 5.8 8 2.6l3.2 3.2M2.5 10.5v2a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-2",
  chart: "M2.5 13.5h11M4.5 13.5V9M8 13.5V3M11.5 13.5V6.5",
  sidebar: "M2.5 3h11a.5.5 0 0 1 .5.5v9a.5.5 0 0 1-.5.5h-11a.5.5 0 0 1-.5-.5v-9a.5.5 0 0 1 .5-.5ZM6 3v10",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Two pages side by side, with the ones that are shown filled in; or one page with a filled column. */
export function PanesIcon({ show }: { show: "together" | "both" | "orig" | "red" }) {
  if (show === "together") {
    return (
      <svg className="icon" width="18" height="16" viewBox="0 0 18 16" aria-hidden="true" focusable="false">
        <rect x="1.5" y="2.5" width="15" height="11" rx="1" stroke="currentColor" strokeWidth="1.3" fill="none" />
        <path d="M7 3h4.5v10H7z" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg className="icon" width="18" height="16" viewBox="0 0 18 16" aria-hidden="true" focusable="false">
      <rect x="1.5" y="2.5" width="6.5" height="11" rx="1" stroke="currentColor" strokeWidth="1.3" fill={show !== "red" ? "currentColor" : "none"} />
      <rect x="10" y="2.5" width="6.5" height="11" rx="1" stroke="currentColor" strokeWidth="1.3" fill={show !== "orig" ? "currentColor" : "none"} />
    </svg>
  );
}

type FileKind = "sheet" | "text" | "picture" | "data" | "pages";
const KIND: Record<string, FileKind> = { xlsx: "sheet", csv: "sheet", image: "picture", json: "data", pdf: "pages" };
const MOTIF: Record<FileKind, string> = {
  sheet: "M5 9h10M5 12.5h10M5 16h10M8.5 9v7M12 9v7M5 9v7M15 9v7",
  text: "M5.5 9.5h9M5.5 12.5h9M5.5 15.5h5.5",
  picture: "M5 16l3.2-4 2.2 2.4 1.8-2L15 16ZM12.7 9.4h.1",
  data: "M8 9c-1.2 0-1.2 1-1.2 1.8s-.3 1.7-1.3 1.7c1 0 1.3.9 1.3 1.7S6.8 16 8 16M12 9c1.2 0 1.2 1 1.2 1.800s.3 1.7 1.3 1.700c-1 0-1.3.9-1.3 1.700S13.2 16 12 16",
  pages: "M5.5 9.500h9M5.5 12h9M5.5 14.500h9M5.5 17h4",
};

/** A page with a hint of what is on it: a grid, lines, a picture. */
export function FileIcon({ source, size = 24 }: { source: string; size?: number }) {
  return (
    <svg className="icon" width={(size * 20) / 24} height={size} viewBox="0 0 20 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor"
      strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12.5 1.500H4a2 2 0 0 0-2 2v17a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7ZM12.5 1.500V7H18" />
      <path d={MOTIF[KIND[source] ?? "text"]} strokeWidth="1.1" />
    </svg>
  );
}

/** A row of choices of which one holds. A choice shown as an icon keeps its name for the tooltip and
 * for screen readers. */
export function Segments<T extends string>({ label, value, choices, onChoose, disabled }: {
  label: string; value: T; choices: { value: T; name: string; icon?: ReactNode; title?: string }[]; onChoose: (value: T) => void; disabled?: boolean;
}) {
  return (
    <span className="seg" role="group" aria-label={label}>
      {choices.map((c) => (
        <button key={c.value} className={value === c.value ? "on" : ""} aria-pressed={value === c.value}
          aria-label={c.icon ? c.name : undefined} title={c.title ?? (c.icon ? c.name : undefined)} disabled={disabled} onClick={() => onChoose(c.value)}>
          {c.icon ?? c.name}
        </button>
      ))}
    </span>
  );
}
