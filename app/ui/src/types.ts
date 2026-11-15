// Shapes from contracts/api/openapi.yaml (contract 0.1.0). Field names are binding.

export type GateState = "PASS" | "REVIEW" | "BLOCK";
export type JobState = "DRAFT" | "DETECTED" | "NEEDS_REVIEW" | "APPROVED" | "EXPORTED" | "BLOCKED";
export type SourceType = "txt" | "csv" | "docx" | "pdf";
export type ItemStatus = "auto" | "review" | "removed_by_user" | "kept_by_user" | "added_by_user";

export interface Job {
  job_id: string;
  state: JobState;
  gate: GateState;
  gate_reasons?: Record<string, number>;
  source_type: SourceType;
  unit_count: number;
  unsupported: string[];
  warnings: string[];
}

export interface Highlight {
  finding_id: string;
  start: number; // Unicode code points, half-open
  end: number;
  category: string;
  status: ItemStatus;
  review_reason?: string | null;
}

export interface Locator {
  kind: "text" | "page_block" | "docx_part" | "csv_cell" | "metadata";
  page?: number | null;
  part?: string | null;
  paragraph?: number | null;
  table?: number | null;
  row?: number | null;
  col?: number | null;
  field?: string | null;
}

export interface UnitView {
  unit_id: string;
  locator: Locator;
  hidden: boolean;
  original: string;
  redacted: string;
  highlights_original: Highlight[];
  highlights_redacted: Highlight[];
}

export interface Health {
  status: "ok" | "degraded";
  engine_version: string;
  contract_version: string;
  models_verified: boolean;
}

export interface Problem {
  code: string;
  message: string;
  reasons?: Record<string, number>;
}

export interface RestoreResult {
  text: string;
  restored: number;
  unknown_tokens: string[];
}
