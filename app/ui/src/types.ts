// Shapes from contracts/api/openapi.yaml (contract 0.4.0). Field names are binding.

export type GateState = "PASS" | "REVIEW" | "BLOCK";
export type JobState = "DRAFT" | "DETECTED" | "NEEDS_REVIEW" | "APPROVED" | "EXPORTED" | "BLOCKED";
export type SourceType = "txt" | "csv" | "docx" | "pdf" | "xlsx";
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
  task_id?: string | null; // history task code (contract 0.4.0)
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
  kind: "text" | "page_block" | "docx_part" | "csv_cell" | "xlsx_cell" | "metadata";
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
  retry_after_seconds?: number;
}

export type VaultStateName = "not_set_up" | "locked" | "unlocked";

export interface VaultStatus {
  state: VaultStateName;
  retention_days: number | null;
}

export interface DeletedCounts {
  documents: number;
  tokens: number;
  decisions: number;
}

/** contracts/schemas/report.schema.json, summary variant (no patient detail). */
export interface Report {
  schema_version: string;
  variant: "summary" | "detailed";
  document: {
    source_type: SourceType;
    units: number;
    hidden_units: number;
    processed_at: string;
    engine_version: string;
    models: { name: string; revision: string; sha256: string }[];
    policy: "Safe Harbor candidate" | "Approved Safe Harbor candidate";
  };
  identified: {
    safe_harbor_ref: string | null;
    category: string;
    count: number;
    action: "tokenized" | "generalized" | "tagged" | "kept_permitted";
    detectors: string[];
  }[];
  accuracy: {
    benchmark: { dataset: string; strict_recall: number; precision: number; per_category: Record<string, number>; source_file: string };
    confidence: { threshold: number; low_confidence_count: number };
    verification: { status: GateState; reasons: Record<string, number> };
    reviewer: { added: number; removed: number; kept: number; agreement: number | null };
  };
  hipaa_checks: { ref: string; name: string; state: "found_removed" | "none_detected" | "not_checkable_in_text"; count: number }[];
  rules_applied: ("dates_to_year" | "age_over_89" | "zip3_restricted_000")[];
  release: { gate: GateState; reviewer: string | null; approved_at: string | null; attestation: boolean };
}

export interface RestoreResult {
  text: string;
  restored: number;
  unknown_tokens: string[];
}

// -- workspace (contract 0.4.0): history, preferences, Test lab. None of these hold patient data. --
export type HistorySource = SourceType | "paste";
export type HistoryState = JobState | "DISCARDED";

export interface HistoryRecord {
  task_id: string;
  created_at: string;
  updated_at: string;
  source: HistorySource;
  state: HistoryState;
  gate: GateState;
  entities: number;
  by_category: Record<string, number>;
  review_open: number;
  kept: number;
  removed: number;
  added: number;
  residual: number;
  downloads: number;
  last_format: string | null;
  approved: boolean;
  engine_version: string;
}

export type Language = "en" | "zh-CN";
export type Density = "standard" | "compact";

export interface Preferences {
  language: Language;
  density: Density;
  clipboard_warning: boolean;
  history_retention_days: number;
  default_formats: Record<string, string>;
}

export interface TestLabCategory {
  identifiers: number;
  replaced: number;
  held: number;
  missed: number;
}

export interface TestLabRun {
  run_id: string;
  state: "running" | "done" | "failed";
  corpus: "original" | "holdout";
  notes: number;
  done: number;
  result: null | {
    identifiers: number;
    replaced: number;
    held_for_review: number;
    missed: number;
    strict_recall: number;
    char_precision: number;
    ms_per_note: number;
    by_category: Record<string, TestLabCategory>;
    missed_examples: { category: string; value: string; context: string }[];
  };
}
