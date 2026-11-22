// Shapes from contracts/api/openapi.yaml (contract 0.1.0). Field names are binding.

export type GateState = "PASS" | "REVIEW" | "BLOCK";
export type JobState = "DRAFT" | "DETECTED" | "NEEDS_REVIEW" | "APPROVED" | "EXPORTED" | "BLOCKED";
export type SourceType = "txt" | "csv" | "docx" | "pdf" | "xlsx" | "json" | "image";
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
  /** Download formats for this file, its own type first (contract 0.4.0). */
  export_formats: string[];
}

/** A file with the names put back (contract 0.4.0): patient data, saved by the browser only. */
export interface RestoredFile {
  name: string;
  blob: Blob;
  restored: number;
  unknown: number;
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
  kind: "text" | "page_block" | "docx_part" | "csv_cell" | "xlsx_cell" | "picture" | "metadata";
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

/** left, top, right, bottom in the page's units, from its top-left corner (contract 0.3.0). */
export type Box = [number, number, number, number];

export interface PageInfo {
  number: number;
  width: number;
  height: number;
}

export interface PageBox {
  finding_id: string;
  page: number;
  box: Box;
}

export interface CoveredArea {
  area_id: string;
  page: number;
  box: Box;
}

export interface View {
  units: UnitView[];
  pages: PageInfo[];
  page_boxes: PageBox[];
  areas: CoveredArea[];
}

export interface Health {
  status: "ok" | "degraded";
  engine_version: string;
  contract_version: string;
  models_verified: boolean;
  text_recognition?: boolean;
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
