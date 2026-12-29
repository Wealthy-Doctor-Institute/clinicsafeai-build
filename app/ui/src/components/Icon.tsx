import type { ReactNode } from "react";

/** The line icons of the app, one weight and size, in the colour of the words beside them: for what a button does. */
const PATHS = {
  plus: "M8 3v10M3 8h10",
  question: "M6.2 6a1.9 1.9 0 1 1 2.6 1.8c-.5.2-.8.6-.8 1.1v.6M8 11.8v.1M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z",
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

/** The screens, in the sidebar: solid shapes of the app's own things (D-67). A new file is a sheet; the dashboard
 * is its dots, one for a file; Restore names is the brackets of a code with the person back in them. */
const SOLID = {
  sheet: "M4 1h7l4 4v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2a1 1 0 0 1 1-1ZM8.100 7v2.600H5.500v1.800h2.600V14h1.800v-2.600h2.600V9.600H9.900V7Z",
  dots: "M1 14.800a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0ZM6.800 14.800a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0ZM6.800 9a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0ZM12.600 14.800a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0ZM12.600 9a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0ZM12.600 3.200a2.200 2.200 0 1 0 4.400 0 2.200 2.200 0 1 0-4.400 0Z",
  folder: "M1 4a1 1 0 0 1 1-1h4.800l1.800 2H16a1 1 0 0 1 1 1v8.500a1 1 0 0 1-1 1H2a1 1 0 0 1-1-1Z",
  clock: "M9 1a8 8 0 1 0 0 16A8 8 0 0 0 9 1ZM8.100 4.500h1.800v4.130l2.800 2.800-1.270 1.270L8.100 9.370Z",
  restore: "M0.500 2h4v2h-2v10h2v2h-4ZM17.500 2h-4v2h2v10h-2v2h4ZM6.700 6.500a2.300 2.300 0 1 0 4.600 0 2.300 2.300 0 1 0-4.600 0ZM4.900 14c0-2.700 1.700-4.200 4.100-4.200s4.100 1.500 4.100 4.200Z",
  people: "M3.700 5.200a2.900 2.900 0 1 0 5.800 0 2.900 2.900 0 1 0-5.800 0ZM1 15.500v-1c0-3 2.300-4.900 5.600-4.900s5.600 1.900 5.600 4.900v1ZM11 7.700a2.400 2.400 0 1 0-.2-4.700 4.400 4.400 0 0 1 .2 4.700ZM13.800 15.500H17v-1c0-2.700-1.700-4.400-4.200-4.600a6 6 0 0 1 1 3.600Z",
  entries: "M1 3h3v2.400H1ZM5.800 3H17v2.400H5.800ZM1 7.800h3v2.400H1ZM5.800 7.800H17v2.400H5.800ZM1 12.600h3V15H1ZM5.800 12.600h7.600V15H5.800Z",
  flask: "M5.500 1h7v1.900h-1.100v4.200l4.300 7.300A1.700 1.700 0 0 1 14.200 17H3.800a1.700 1.700 0 0 1-1.500-2.600l4.300-7.300V2.900H5.500Z",
  sliders: "M1 4.600h8.200a2.700 2.700 0 0 1 5.200 0H17v1.800h-2.600a2.700 2.700 0 0 1-5.200 0H1ZM1 11.600h2.600a2.700 2.700 0 0 1 5.200 0H17v1.800H8.800a2.700 2.700 0 0 1-5.200 0H1Z",
  book: "M1 3.200c2.700-.8 5.300-.6 7.300.6v11.600c-2-1.200-4.600-1.400-7.300-.6ZM17 3.200c-2.700-.8-5.300-.6-7.300.6v11.600c2-1.200 4.600-1.400 7.300-.6Z",
  padlock: "M4.800 8V5.200a4.200 4.200 0 0 1 8.400 0V8h.8a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1ZM6.700 8h4.600V5.200a2.300 2.300 0 0 0-4.600 0Z",
  door: "M1 1h9.500v16H1ZM7.200 8a1 1 0 1 0 0 2 1 1 0 1 0 0-2ZM12 8.100h1.900V5.800L17.300 9l-3.400 3.200V9.900H12Z",
} as const;

export type ScreenIconName = keyof typeof SOLID;

export function ScreenIcon({ name }: { name: ScreenIconName }) {
  return (
    <svg className="icon" width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <path d={SOLID[name]} fill="currentColor" fillRule="evenodd" />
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

type FileKind = "word" | "excel" | "csv" | "pdf" | "picture" | "data" | "text";
const KIND: Record<string, FileKind> = { docx: "word", xlsx: "excel", csv: "csv", pdf: "pdf", image: "picture", json: "data" };
/** What is on the sheet: a letter, or the look of what is in the file, and how wide it is drawn (0: filled). No two
 * have the same shape, so they are told apart without their colours too. */
const ON_IT: Record<FileKind, [drawing: string, width: number]> = {
  word: ["M3.200 8.800l1.900 6L8 9.300l2.900 5.500 1.900-6", 1.8],
  excel: ["M4.800 8.800l6.400 6M11.200 8.800l-6.400 6", 1.8],
  csv: ["M3.500 8.700h9v6.200h-9ZM3.500 11.800h9M8 8.700v6.200", 1.3],
  pdf: ["M3 8h10v8H3ZM5 10v1h6v-1ZM5 13v1h4v-1Z", 0],
  picture: ["M2.500 15l3.700-5.200 2.600 3.400 1.500-1.700L13.500 15Z", 0],
  data: ["M6.500 8.300c-2 0-.5 3.500-2.500 3.500 2 0 .5 3.500 2.500 3.500M9.500 8.300c2 0 .5 3.500 2.500 3.500-2 0-.5 3.500-2.500 3.500", 1.3],
  text: ["M3.500 9h9M3.500 11.900h9M3.500 14.800h5", 1.3],
};

/** The kind of a file: a small sheet in a colour of its own, with a letter or a shape, so that Word, Excel, PDF,
 * text and pictures are told apart at a glance. The same wherever a file is listed (D-67). */
export function FileIcon({ source, size = 18 }: { source: string; size?: number }) {
  const kind = KIND[source] ?? "text";
  const [drawing, width] = ON_IT[kind];
  return (
    <svg className={`tile k-${kind}`} width={(size * 16) / 18} height={size} viewBox="0 0 16 18" aria-hidden="true" focusable="false">
      <path d="M1.500 0H10l6 6v10.500a1.500 1.500 0 0 1-1.500 1.500h-13A1.500 1.500 0 0 1 0 16.500v-15A1.500 1.500 0 0 1 1.500 0Z" fill="currentColor" />
      <path d="M10 0l6 6h-4.500A1.500 1.500 0 0 1 10 4.500Z" fill="#fff" fillOpacity="0.45" />
      {width === 0 ? <path d={drawing} fill="#fff" fillRule="evenodd" />
        : <path d={drawing} fill="none" stroke="#fff" strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />}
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
