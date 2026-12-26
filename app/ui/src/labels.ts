// Physician-facing wording (spec 7.3): plain language, no technical terms, every problem says what
// to do next. Never "HIPAA compliant" or "de-identified" (CLAUDE.md invariant 8).
import type { Key } from "./i18n.ts";
import type { GateState, Highlight, JobState, Locator } from "./types.ts";

export type Family = "name" | "date" | "id" | "place" | "organization" | "contact" | "other";

const CATEGORY: Record<string, [label: string, family: Family]> = {
  PATIENT: ["Patient name", "name"],
  DOCTOR: ["Clinician name", "name"],
  PERSON: ["Other person's name", "name"],
  USERNAME: ["Username", "name"],
  DATE: ["Date", "date"],
  AGE: ["Age", "other"],
  SSN: ["Social Security number", "id"],
  MRN: ["Medical record number", "id"],
  HEALTH_PLAN: ["Health plan number", "id"],
  ACCOUNT: ["Account number", "id"],
  LICENSE: ["Licence or certificate number", "id"],
  VEHICLE: ["Vehicle identifier", "id"],
  DEVICE: ["Device identifier", "id"],
  BIOMETRIC: ["Biometric identifier", "id"],
  ID: ["Other identifying detail", "other"], // Safe Harbor (R): any other unique number, characteristic or code
  STREET: ["Street address", "place"],
  CITY: ["City or town", "place"],
  ZIP: ["ZIP code", "place"],
  LOCATION: ["Place", "place"],
  HOSPITAL: ["Hospital or clinic", "place"],
  ORGANIZATION: ["Employer or organization", "organization"],
  STATE: ["State or province", "place"],
  COUNTRY: ["Country", "place"],
  PHONE: ["Phone number", "contact"],
  FAX: ["Fax number", "contact"],
  EMAIL: ["Email address", "contact"],
  URL: ["Web address", "contact"],
  IP: ["IP address", "contact"],
  PROFESSION: ["Occupation", "other"],
  WORDING: ["Your wording", "other"],
};

export const FAMILY_LABEL: Record<Family, string> = {
  name: "Name",
  date: "Date",
  id: "ID number",
  place: "Place",
  organization: "Organization",
  contact: "Contact",
  other: "Other",
};

/** Categories offered when the physician marks missed text, most common first. */
export const ADDABLE = [
  "PATIENT", "PERSON", "DOCTOR", "DATE", "MRN", "PHONE", "EMAIL", "STREET", "CITY", "ZIP",
  "HOSPITAL", "LOCATION", "ORGANIZATION", "SSN", "HEALTH_PLAN", "ACCOUNT", "FAX", "URL", "AGE", "ID",
  "LICENSE", "DEVICE", "VEHICLE", "BIOMETRIC", "USERNAME", "IP",
];

export const categoryLabel = (c: string) => CATEGORY[c]?.[0] ?? "Identifying information";
export const family = (c: string): Family => CATEGORY[c]?.[1] ?? "other";

type SummaryItem = Pick<Highlight, "category" | "status"> & { original: string; replacement: string; hidden: boolean };

/** Omitted metadata, covered overlaps and values kept by the age or location rules are not replacements. */
export function replacementCounts(items: SummaryItem[]): [Family, number][] {
  const counts = new Map<Family, number>();
  for (const i of items) {
    if (i.hidden || i.status === "review" || i.status === "kept_by_user" || i.category === "WORDING"
        || !i.replacement || i.original === i.replacement) continue;
    const key = family(i.category);
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1]);
}

/** Counts by type as counts by family, for a bar of colours. */
export function familyCounts(byCategory: Record<string, number>): [Family, number][] {
  const counts = new Map<Family, number>();
  for (const [category, n] of Object.entries(byCategory)) if (n > 0) counts.set(family(category), (counts.get(family(category)) ?? 0) + n);
  return [...counts];
}

export const GATE: Record<GateState, { label: string; tone: "ok" | "warn" | "stop" }> = {
  PASS: { label: "Ready to share", tone: "ok" },
  REVIEW: { label: "Needs your check", tone: "warn" },
  BLOCK: { label: "Can't be shared yet", tone: "stop" },
};

/** Dictionary key of the state label (src/i18n.ts), for the translated screens. */
export function stateKey(state: JobState | "DISCARDED", gate: GateState): Key {
  if (state === "BLOCKED" || state === "APPROVED" || state === "EXPORTED" || state === "DISCARDED") return `state.${state}`;
  if (gate === "BLOCK") return "state.BLOCKED";
  return gate === "PASS" ? "state.READY" : "state.NEEDS_REVIEW";
}

/** Plain wording for a "Needs your check" item (R2.6). */
export function reviewWording(h: Highlight): string {
  if (h.review_reason === "verifier") return "A second check found this in the shared version.";
  // D-51: found only once the download was laid out (beside a code, on a joined line).
  if (h.review_reason === "download_check")
    return "This reads as identifying once the file is laid out for download, next to other words or a code. Hide it, or show it as written if it does not identify anyone.";
  if (h.review_reason === "lowercase_name" || family(h.category) === "name") return "This looks like a person's name.";
  // QA-009: a role, a rare event or a rare condition can point to one person without naming them.
  if (h.category === "ID") return "This detail could show who the person is, even without a name. Hide it if it could.";
  return `This might be a ${categoryLabel(h.category).toLowerCase()}.`;
}

export const STATUS_WORDING: Record<string, string> = {
  auto: "Hidden automatically",
  review: "Needs your check",
  removed_by_user: "Hidden by you",
  kept_by_user: "Shown as written, by you",
  added_by_user: "Added by you",
};

/** The two choices for a word (D-41): what each button does, in the words of the version to share. */
export const HIDE = "Keep it hidden";
export const SHOW = "Show it as written";

/** What Settings says after the days to keep records were saved. */
export function daysKept(n: number): string {
  return `Records are now kept for ${n === 1 ? "1 day" : `${n} days`}.`;
}

/** Why a file can't be shared yet, or what still needs a check (gate reasons). */
export function reasonWording(code: string, n: number): string {
  const items = n === 1 ? "1 item" : `${n} items`;
  switch (code) {
    case "low_confidence":
      return `${items} might be identifying information.`;
    case "lowercase_name":
      return `${items} look${n === 1 ? "s" : ""} like a person's name written in lower case.`;
    case "verifier":
      return `${items} found by the second check.`;
    case "download_check":
      return `${items} found when the download was laid out. Check ${n === 1 ? "it" : "them"} before you approve.`;
    case "unsupported_content":
      return "Part of this file could not be read, so it can't be checked.";
    case "scanned_page":
      return "A page is a scanned picture. Scanned pages can't be checked yet.";
    case "detector_error":
      return `${n === 1 ? "1 part" : `${n} parts`} of this file couldn't be checked, so ${n === 1 ? "it is" : "they are"} hidden on the right and the file can't be shared. Please add the file again or contact support.`;
    case "export_rescan":
      return "The final check stopped the download. Check the version to share and mark any remaining identifying details. After you confirm again, you can retry or choose another format. Every download is checked.";
    case "timeout":
      return "Checking this file took too long. Please split it into smaller files and try again.";
    default:
      return "This file can't be shared yet. Please add it again or contact support.";
  }
}

/** Short position marker for a block of text (R2.8). */
/** Plain names for the hidden fields a file can hold (documents/*_adapter.py). */
const FIELD_LABEL: Record<string, string> = {
  exif_date: "Picture details: date taken",
  exif_person: "Picture details: author or owner",
  exif: "Picture details",
  gps: "Picture details: location",
  picture_text: "Picture details",
  xmp: "Picture details",
  formula: "Spreadsheet formula",
  comment: "Comment",
  comment_author: "Comment author",
  sheet_name: "Sheet name",
  defined_name: "Named cell range",
  link: "Link",
  phonetic_guide: "Pronunciation guide",
  sheet_part: "Other sheet content",
  workbook_part: "Other workbook content",
  revision_author: "Author of a tracked change",
  account: "Account name",
  custom_property: "Custom property",
  custom_property_name: "Custom property name",
  document_variable: "Document variable",
  mail_merge: "Mail merge field",
};

export function locatorLabel(loc: Locator): string {
  switch (loc.kind) {
    case "page_block":
      return loc.page ? `Page ${loc.page}` : "";
    case "csv_cell":
      return `Row ${(loc.row ?? 0) + 1}`;
    case "xlsx_cell":
      return `Sheet ${(loc.table ?? 0) + 1}, row ${(loc.row ?? 0) + 1}`;
    case "picture":
      return loc.page ? `Page ${loc.page}, text read from a picture` : "Text read from a picture";
    case "metadata":
      if (!loc.field) return "Document property";
      return FIELD_LABEL[loc.field] ?? `Document property: ${loc.field.replace(/_/g, " ")}`;
    case "docx_part": {
      const part = loc.part ?? "body";
      if (part === "body") return "";
      if (part.startsWith("header")) return "Header";
      if (part.startsWith("footer")) return "Footer";
      if (part === "comments") return "Comment";
      if (part.startsWith("tracked")) return "Tracked change";
      if (part.startsWith("footnote")) return "Footnote";
      return "Other part";
    }
    default:
      return "";
  }
}

/** Shown once for each approved file (spec 7.4): one line for each thing that matters. */
export const AI_REMINDER = [
  "Use only an AI service covered by your practice's Business Associate Agreement.",
  "Do not use a personal account.",
  "Refer to patients only by their codes, for example [PATIENT-7K3Q9F].",
];

export const ATTESTATION = "I know of no remaining information that could identify the patient.";
