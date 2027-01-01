// Shapes from contracts/api/openapi.yaml (contract 0.8.0). Field names are binding.

export type GateState = "PASS" | "REVIEW" | "BLOCK";
export type JobState = "DRAFT" | "PROCESSING" | "DETECTED" | "NEEDS_REVIEW" | "APPROVED" | "EXPORTED" | "BLOCKED";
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
  /** Download formats for this file, its own type first (D-33). */
  export_formats: string[];
  task_id?: string | null; // history task code (D-35)
  /** Replaced items a page download shows by their type only, because the code does not fit (0.6.0). */
  page_codes_short?: number;
  /** While the file is checked in the background (contract 0.8.0, D-46). */
  progress?: { done: number; total: number; queued?: number };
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
  /** Contract 0.12.0 (D-53): items of the same type and value share a group, in this file only. */
  group?: string | null;
  group_size?: number;
  /** Contract 0.14.0: "Keep it hidden" may be remembered for later files. */
  can_remember?: boolean;
  /** Contract 0.12.0: an ordinary word, so "Show it as written" may be remembered for later files. */
  ordinary_word?: boolean;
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
  /** Faces, barcodes and QR codes found on the page; each is painted over in page downloads (0.9.0). */
  marks?: { kind: "face" | "barcode" | "qr"; box: Box }[];
}

/** Re-identification risk of a table, on the version to share (contract 0.9.0). */
export interface TableRisk {
  applies: boolean;
  k: number;
  rows: number;
  at_risk: number;
  smallest_group?: number | null;
  columns: { sheet: number; column: number; name: string; kind: string }[];
  suggestions: { sheet: number; column: number; name: string; action: "age_band" | "decade" | "drop"; at_risk_after: number }[];
}

/** The clinic's word lists, kept in the vault (contract 0.9.0). */
/** A decision remembered from a review (contract 0.12.0, D-53). */
export interface RememberedEntry {
  text: string;
  category: string | null;
  action: "replace" | "keep";
  on?: string;
}

export interface WordLists {
  always: { text: string; category: string }[];
  never: string[];
  /** Contract 0.12.0: optional on PUT; when sent, entries left out are removed. */
  remembered?: RememberedEntry[];
  /** Contract 0.16.0: which lists these are; a save made from lists somebody has changed since is refused. */
  version?: string;
  /** Entries left out: names, for a person who may not see names. */
  hidden?: number;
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
  /** Contract 0.15.0: the models are still being verified and loaded; a file added now waits. */
  models_loading: boolean;
  text_recognition?: boolean;
  /** Contract 0.17.0: BitLocker or FileVault was confirmed when the app started. */
  drive_encrypted?: boolean;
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
  /** While locked, what opens the saved names now (contract 0.19.0): the PIN after a lock, the password when the app has
   * started; earlier_pin: saved by 1.7.1 or before, whose PIN is asked for once. */
  unlock_with?: "password" | "pin" | "earlier_pin";
  /** Present, and true, once that earlier PIN was accepted: a password is chosen next (contract 0.19.0). */
  choose_password?: boolean;
  /** Present while the wait after wrong tries runs (contract 0.19.0). */
  wait_seconds?: number;
  /** Present, and true, while the saved names are locked and this computer holds no way to their key
   * (contract 0.11.0): the lock screen opens on the recovery form. */
  recovery_needed?: boolean;
  /** Present, and true, while the key an earlier version kept is still on this computer (contract 0.19.0): Settings says so. */
  old_key_left?: boolean;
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
    benchmark: { dataset: string; strict_recall: number; precision: number; per_category: Record<string, number>; source_file: string;
      /** Contract 0.15.0: the same version on notes by an author who had not seen the rules. */
      unfamiliar?: { dataset: string; hidden: number; held: number; visible: number; precision: number } };
    confidence: { threshold: number; low_confidence_count: number };
    verification: { status: GateState; reasons: Record<string, number> };
    reviewer: { added: number; removed: number; kept: number; agreement: number | null };
  };
  hipaa_checks: { ref: string; name: string; state: "found_removed" | "none_detected" | "not_checkable_in_text"; count: number }[];
  rules_applied: ("dates_to_year" | "age_over_89" | "zip3_restricted_000" | "names_joined_across_files")[];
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

/** Contract 0.17.0: the AI answers that had their names put back on one day, and how many codes that were. */
export interface RestoredDay {
  day: string;
  answers: number;
  codes: number;
}

export interface HistoryAnswer {
  items: HistoryRecord[];
  restored: RestoredDay[];
  retention_days: number;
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
