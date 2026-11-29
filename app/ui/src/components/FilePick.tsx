import { useRef, useState, type DragEvent } from "react";

type Props = {
  accept: string;
  file: File | null;
  onFile: (file: File | null) => void;
  disabled?: boolean;
  hint?: string;
};

function size(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Choose or drop one file: a real button and the chosen file's name, never the browser's raw file field. */
export function FilePick({ accept, file, onFile, disabled = false, hint }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (!disabled && e.dataTransfer.files?.[0]) onFile(e.dataTransfer.files[0]);
  };
  return (
    <div
      className={`file-pick${over ? " over" : ""}${disabled ? " off" : ""}`}
      onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
    >
      <div className="file-row">
        {file ? (
          <span className="file-chip">
            <span className="file-icon" aria-hidden="true" />
            <span className="file-name">{file.name}</span>
            <span className="muted small">{size(file.size)}</span>
            <button type="button" className="remove" aria-label="Remove this file" disabled={disabled}
              onClick={() => onFile(null)}>×</button>
          </span>
        ) : (
          <span className="muted">Drop the file here, or</span>
        )}
        <button type="button" disabled={disabled} onClick={() => input.current?.click()}>
          {file ? "Choose another file" : "Choose a file"}
        </button>
      </div>
      {hint && <p className="muted small hint">{hint}</p>}
      <input ref={input} type="file" accept={accept} hidden
        onChange={(e) => { onFile(e.target.files?.[0] ?? null); e.target.value = ""; }} />
    </div>
  );
}
