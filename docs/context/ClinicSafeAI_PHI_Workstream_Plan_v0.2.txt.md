# ClinicSafeAI PHI Workstream Implementation Plan v0.2 (text extract)

Extracted with pdftotext from ClinicSafeAI_PHI_Workstream_Plan_v0.2.pdf (11 pages). Figures 1 and 2 are images; see the PDF (pages 3-4).

```text
PHI COMPONENT IMPLEMENTATION BRIEF | V0.2


ClinicSafeAI: PHI Workstream
PHI and document privacy component for the existing clinic MVP dashboard
Note: Three-person delivery plan • Architecture • Ownership • Release gates
DELIVERY PRINCIPLE Build the clinic dashboard, not an accidental Piixie clone. Reuse or integrate
proven privacy components where they satisfy clinic requirements; build only the missing capabilities.

PHI ENGINE — YOU | DATA / DOCUMENTS — DEV 2 | APP / INTEGRATION — DEV 3
Detection + privacy policy | Extraction + format-safe output | Review UI + clinic MVP wiring
Presidio + GLiNER benchmark | PDF / DOCX / XLSX / OCR / SQL | Approvals + packaging + security



Product context
Xiao has described two separate products: (1) making the existing clinic MVP dashboard
production-ready, and (2) a future AI-driven, personalized and explainable financial planning app for
physicians. PHI processing is only one supporting component of the clinic dashboard. This brief specifies
that privacy component and its integration boundaries; it is NOT a complete product requirements
document for the clinic dashboard or the finance app. Shared technical infrastructure is possible, but each
domain requires its own privacy policy.


Document basis
Nov 3 project messages and the supplied ClinicSafeAI research notes, supplemented with public project
documentation and HHS guidance. Existing clinic MVP code and actual clinic data contracts were not
supplied; those are discovery dependencies.
Note: Status: proposed architecture · Not an approved clinical deployment plan


01 / ALIGNMENT



Executive decisions and MVP boundaries
Note: Make the scope explicit before writing production code.
WHAT WE ARE ACTUALLY SHIPPING A privacy-processing component and simple review workflow
that the existing clinic MVP can call. A standalone desktop build is optional and depends on clinic
deployment requirements.



Confirmed direction vs. open assumptions
Supported by project discussion | Not yet confirmed
Clinic MVP dashboard exists and needs production migration. | Exact dashboard features, framework,
hosting and deployment model.
PHI processing is a supporting component of the clinic app. | Which clinical records, EHRs and file types
are required in release 1.
Piixie looks close to desired de-identification capabilities. | Build in-house, license Piixie, or embed
OpenMed / Presidio.
Finance app is a later strategic direction. | Finance-specific data contract and legal/compliance
requirements.



MVP included
• Local or clinic-controlled ingestion of TXT, PDF, DOCX, CSV/XLSX, plus one scanned-document/OCR
path.
• Schema-aware rules, Presidio baseline, optional GLiNER-PII after a benchmark.
• Permanent redaction / field transformation, independent residual scan, human review and approved
export.
• Integration contract for the existing clinic dashboard; minimal job and audit metadata.


Explicitly deferred
• Direct EHR write-back, automatic AI cloud uploads, full DICOM image de-identification, broad enterprise
SSO and cross-clinic tenancy.
• Claims of automated HIPAA certification; direct clinical decision-making; production use of real PHI
without prior approvals.
FIRST DECISION GATE In the first milestone, test Piixie and OpenMed against the same synthetic
fixtures as our baseline. If a product meets the data-format, security, accuracy, licensing and integration
requirements, prefer integrating it.



02 / ARCHITECTURE



Data-to-output system architecture
Note: One controlled trust boundary; every output must pass the same release policy.
Note: Figure 1. Proposed processing stages. Unsupported content and validation failures go to
quarantine, never directly to export.


Core interfaces
Stage | Receives → Emits
Ingestion | Source file / approved connector → immutable job reference + source manifest
Normalization | Raw source → typed document, spans/coordinates, tables, metadata inventory
Detection | Normalized record → entity findings with detector and location provenance
Transformation | Findings + selected policy → candidate redacted content + transformation ledger
Validation | Candidate content → independent checks + explicit review requirements
Export | Approved candidate → output files + non-PHI audit receipt

TRUST BOUNDARY Raw documents, OCR results, detected text spans and reversible mappings remain
inside the approved clinic-controlled environment. The AI destination never gets the original record by
default.



03 / DATA ENGINEERING
Document ingestion and normalized data model
Note: Owner: Developer 2 · Must handle both text content and hidden content.
Format | Extraction requirements | MVP?
TXT / JSON | Character offsets; nested keys; escaped text. | Yes
PDF / DOCX | Text, tables, headers, footers, annotations, embedded content, metadata. | Yes
CSV / XLSX | Columns, types, sheet names, hidden rows/columns, formulas, comments. | Yes
Scanned PDF / image | Offline OCR; page regions and coordinates; low-confidence flag. | One path
SQL / EHR / FHIR | Read-only connectors; key relationships; schema and access review. | Later / as
needed
DICOM / medical images | Pixels and metadata require dedicated validated workflow. | Later



Canonical intermediate representation (CIR)
All format adapters must emit a common internal object. The PHI engine must not need to parse PDF or
Excel directly.
Object | Required fields
Job | job_id, policy_id, source_type, checksum, ingestion status
ContentUnit | unit_id, kind (text / cell / image), text, source locator, parent and order
Locator | file/page/paragraph/table/cell OR polygon bounding box; offset convention
FieldSchema | field name, privacy class, data type, declared transformation
MetadataItem | name, value location, source visibility and review flag



Critical integrity rule
Redaction must remove original content from the exported file. An opaque rectangle over a PDF is not
sufficient if the text remains extractable. Metadata, comments and hidden objects require explicit
sanitization. If a format cannot be safely reconstructed, block export or convert to an approved flattened
output.
DEVELOPER 2 ACCEPTANCE Given a synthetic file with identifiers in visible text and hidden content,
every content unit must appear in the manifest. Safe output must contain no recoverable seed identifiers
or omitted unsupported objects.



04 / PHI ENGINE



Detection, rules and benchmark strategy
Note: Owner: You · The privacy engine is an interchangeable module, not a hard-coded model.
Note: Figure 2. Dependency flow across the three workstreams. Each owner can build against the shared
interface and synthetic fixtures.


Detector composition
Component | Use and decision
Deterministic schema rules | Required for known columns (MRN, DOB, IDs), format-specific validators,
and clinic-specific rules.
Presidio Analyzer | Baseline NER and pattern orchestration; Presidio Anonymizer assists text
transformation.
GLiNER-PII adapter | Candidate supplemental span detector; enable only if category-level tests show
value.
OpenMed adapter | Build-vs-buy evaluation candidate; assess policy, multimodal and release support.
Independent scan | Separate validation config, explicit known-ID checks and fail-closed unknown-field
behavior.



Standard detection output
Every detector returns normalized entity_type, start/end or bounding box, confidence (if meaningful),
detector_id/version, source locator and proposed policy action. The aggregator resolves overlapping
spans while preserving provenance. Never write raw matched strings into routine audit logs.


Benchmark design
• Create versioned synthetic notes and tables with complete hand-labeled identifier spans; include rare
names, MRNs, family members, broken OCR, mixed dates and malformed input.
• Run identical fixtures through Presidio-only, rules + Presidio, rules + Presidio + GLiNER-PII, and a
candidate OpenMed configuration.
• Report precision, recall, false negatives per identifier category, clinical utility, processing time, peak
memory and release-gate failures.
• Do not infer safety from vendor F1 or a single aggregate score; repeat on authorized real clinical
samples only after governance approval.


05 / POLICY & GATES



De-identification decisions and export safety
Note: Owner: You defines technical policy; clinic privacy/qualified expert approves legal interpretation.
Profile | Purpose | Release posture
RESTRICTED_PSEUDONYMIZED | Internal linked analysis where exact timelines or joins may be
needed. | Treat as protected; clinic-restricted only.
SAFE_HARBOR_CANDIDATE | Apply HIPAA Safe Harbor identifier rules where the clinic is
U.S.-regulated. | Not releasable until all criteria and organizational checks pass.
EXPERT_DETERMINATION | Data-specific transformations under qualified expert assessment. |
Release only per documented expert determination.
Fail-closed release gate
• Block when a detector times out, a file object is unsupported, OCR coverage is poor, unknown columns
remain, a reviewer has not finished, or the independent scan finds unresolved identifiers.
• Perform structural verification: expected row and page coverage, document integrity, preserved clinical
fields, and join-key consistency where allowed.
• Require a role-authorized human review; approval and export actions generate a versioned, non-PHI
audit receipt.
• Keep a separate restricted token vault if linkage is required; never expose re-identification mappings to
the analysis model or ordinary UI.


Policy fact that cannot be skipped
HIPAA recognizes Safe Harbor and Expert Determination as two distinct methods. Model predictions or
successful automated checks do not themselves establish either method. Jurisdiction must be confirmed,
and financial PII needs a different policy configuration. [R4]
DATA RELEASE STATES DRAFT → DETECTED → TRANSFORMED → NEEDS_REVIEW →
APPROVED_FOR_SPECIFIED_USE → EXPORTED. Any security or policy error moves the job to
BLOCKED.



06 / PRODUCT WORKFLOW



Review interface and clinic MVP integration
Note: Owner: Developer 3 · Start with the dashboard’s existing stack once inspected.


Four screens, no extra complexity
Screen | User action | Required behavior
1. Import | Drag/drop file or select dataset. | File types, processing location and data policy shown
before run.
2. Findings | Inspect highlights and categorized entity count. | Side-by-side original/candidate; page/cell
navigation.
3. Review | Correct mistakes and approve allowed actions. | Manual edits tracked; unresolved risk
blocks approval.
4. Export | Save approved artifact or send to authorized workflow. | No hidden outbound upload; audit
receipt and status visible.



Application strategy
Reuse the existing clinic dashboard UI if feasible. The PHI engine should offer local callable functions / a
clinic-controlled API, not assume a public SaaS server. If the clinic explicitly requires a self-contained
Windows/Mac installation, package the same service and UI as a desktop application in a later
deployment step.


API boundary (internal example)
Operation | Request → Response
create_job | Source reference + policy + requester → job_id; no raw PHI in job logs
get_manifest | job_id → units, formats, processing status, unsupported items
get_findings | job_id → authorized, scoped findings and UI coordinates
approve_job | job_id + reviewer + policy checks → approved or blocked state
export_job | approved job_id + authorized destination → export artifact / receipt



Mandatory controls
Role-based access, signed releases, encryption, retention rules, PHI-free telemetry, secure temporary
files, allowlisted destinations, and explicit offline behavior. Do not expose a local backend on the network
without authentication. Clipboard export must be user-triggered and warned about OS clipboard
history/sync.


07 / RESPONSIBILITIES



Three-person ownership and handoffs
Note: One owner per subsystem; shared acceptance tests prevent integration surprises.
Owner | Accountability | Measurable deliverable
YOU — PHI Lead | Detector adapters, schema rules, policy transforms, release-check logic, annotated
synthetic corpus, benchmarks. | `privacy-core` package; baseline + comparison report; known-identifier
block tests.
DEV 2 — Data + Documents | Format adapters, canonical content model, OCR, page/cell coordinates,
redacted file reconstruction, safe export. | `document-core` package; fixtures across formats; metadata
and redaction integrity tests.
DEV 3 — App + Integration | Review UI, job workflow, secure app config, approvals, audit display, clinic
dashboard wiring, packaging. | Working user flow; fake/real adapter integration; no implicit cloud
transfer.



Who owns what at system boundaries?
Decision / task | Accountable | Consulted
Detection labels, PHI false negatives, privacy logic | You | Dev 2; clinician/privacy reviewer
Unsupported file types, OCR, PDF redaction quality | Dev 2 | You
Approval UX, permissions, deployment and integration | Dev 3 | You; Dev 2
Real-data authorization and release policy | Clinic / product owner | You; qualified privacy/legal expert
MVP prioritization and acceptance | Xiao / product owner | All three developers
Weekly integration ceremony
At the start of each week: agree schema/API changes. In the middle: merge a vertical slice. At the end:
run one synthetic file through import → findings → review → validation → export. No owner should wait
for another subsystem before using mock fixtures.


08 / IMPLEMENTATION



Suggested eight-week pilot plan
Note: Indicative if three developers have meaningful weekly capacity; not a production or compliance
guarantee.
Window | You — PHI engine | Dev 2 — Documents | Dev 3 — App
Week 1 | Baseline Presidio; test corpus and scoring spec. | Audit existing MVP data paths; CIR
schema. | Audit dashboard code, auth and deployment; mock UI.
Week 2 | Rule and label registry; normalized detector interface. | TXT, JSON, CSV, DOCX extraction;
locator parity. | Job states, upload and mock review UI.
Weeks 3–4 | GLiNER/OpenMed trials; masking policies; unit tests. | PDF and XLSX; scanned/OCR
path; robust export. | Live findings, manual corrections and approvals.
Weeks 5–6 | Independent validation and fail-closed tests. | Redaction integrity, metadata and failure
injection. | Dashboard integration, permissions, offline checks.
Weeks 7–8 | Benchmark report; remediation; privacy-review package. | Regression fixtures; encrypted
temporary-file handling. | Packaging, operator guides, pilot demo and audit UI.



Milestones with demonstration gates
Gate | What must be shown before advancing
G0 — Build/buy | External options compared on same sample inputs; licensing and network boundary
documented.
G1 — Core pipeline | Synthetic note + table process end to end; one sample of safe export per format.
G2 — Human review | Reviewer can correct entity spans, see policy state and explicitly approve.
G3 — Safety | Known leaks, detector crash and hidden-content fixtures block release.
G4 — Pilot candidate | Security/privacy review, deployment restrictions and user instructions agreed.

SCHEDULING RULE If only one or two team members are part-time, reduce release-1 file types and
keep the same validation gates. Do not compress privacy review to meet a calendar date.



09 / RELEASE QUALITY
Acceptance and test matrix
Note: The system must prove safe failure behavior as well as detection capability.
Test area | Evidence required | Owner
Detection coverage | Span-level recall and precision by identifier type; adjudicated false-negative
samples. | You
Policy checks | All selected rules enforced; date/age/generalization cases; unauthorized releases
denied. | You
Clinical preservation | Required clinical fields unchanged, apart from explicit policy transforms. | You +
clinician
Document integrity | No recoverable seeded identifiers in PDF text layers, metadata, hidden fields or
images. | Dev 2
Data integrity | Row count, linkage behavior and type invariants hold for allowed policy. | Dev 2
Offline + isolation | With network blocked, local mode completes and no PHI-bearing telemetry/logs
appear. | Dev 3
User experience | Reviewer can correct, block, approve and export with clear status changes. | Dev 3
Failure injection | Detector timeout, missing schema, corrupt PDF, bad OCR or blocked destination fail
closed. | All



How to report results
A pilot report includes dataset source and restrictions, fixture count, covered identifier labels, exact
policy/model versions, confusion counts, category-level recall/precision, leaks found in final artifacts, and
time per page/file. Proposed go/no-go thresholds must be approved before the test. Zero observed leaks
in a small sample does not prove universal safety.


No real PHI before approvals
Use synthetic data for all engineering fixtures and vendor comparisons. Any later use of clinic records
requires the clinic’s authorization, secure handling, relevant agreements and privacy/security review. Do
not send them to personal AI chats or public demos.


10 / STRATEGY



Build versus integrate: decision scorecard
Note: Choose the quickest route to the clinic dashboard while preserving control of regulated data.
Criterion | Question to answer | Decision evidence
Coverage | Does it work with our PDF, DOCX, Excel, scanned and structured sources? | Same held-out
synthetic fixtures
Detection | Does it miss fewer important identifiers than our Presidio baseline? | Per-label recall and
false-negative review
Release control | Can we implement approval, quarantine and verifiable export? | Failure tests and API
surface
Local privacy | Where do raw files, OCR output, caches and token mappings go? | Offline packet
capture, storage audit
Integration | Can the MVP dashboard call it, and can we inspect results? | SDK/API/CLI test
Commercial/legal | License for internal use, redistribution, support and model weights? | Written
license/vendor review
Cost/latency | Can it run on clinic hardware at required throughput? | CPU/RAM/page benchmarks



Default recommendation
Presidio + deterministic rules are the known, composable baseline. Benchmark GLiNER-PII and
OpenMed as candidates rather than mandatory dependencies. Evaluate Piixie as a ready-made product
or potential component, but confirm integration API, redistribution, local data storage, and clinical review
requirements before commitment. [R1] [R2] [R3]


Top risks
Risk | Mitigation
Existing MVP architecture unknown | Inspect repository and deployment first; avoid selecting a desktop
stack blindly.
OCR/text-offset mismatches | Round-trip location tests; display confidence and block unsupported
regions.
High model recall hides specific misses | Per-label false-negative audits; clinic-specific tests and manual
review.
Invisible data survives redaction | Reopen exported files and extract text/metadata; test embedded
images.
Legal de-identification misunderstood | Separate technical release gate from organizational/legal
authorization.
Scope expands to finance too early | Stable core interfaces now; finance-specific policies later.



11 / NEXT ACTIONS



Immediate assignments and open decisions
Note: The next week should produce evidence and executable integration contracts, not a long
speculative rebuild.
Who | First concrete tasks
You | Own canonical PHI categories, rule policy, Presidio baseline, synthetic benchmark set and
GLiNER/OpenMed evaluation plan.
Dev 2 | Inventory formats in existing MVP, build CIR spec and one PDF/CSV extraction-to-output fixture.
Dev 3 | Inspect MVP repository, capture current screen/data flow, implement mock
import/review/approval and define deployment constraints.
Xiao / clinic | Provide MVP access, business workflow, target user, required file samples in synthetic
form, hosting decision and release authority.
Decision checklist for the kickoff meeting
• Which workflow does the current clinic dashboard solve? What input and output does it need?
• Will the privacy component run on each physician laptop, on a clinic server, or inside the existing app?
• What formats must work at launch? Are scanned documents and medical imaging required?
• Do outputs need cross-record linkage? Are Safe Harbor candidates or restricted pseudonymous records
expected?
• Do physicians copy sanitized results into an AI tool, or will the dashboard call an authorized API?
• Who approves PHI handling, real-data testing, the release policy, and product pilot readiness?


References and provenance
[I1] Internal Xiao project messages (Nov 3, 2026), supplied in conversation: clinic MVP, PHI as a
component, finance application, build-vs-buy question.
[I2] Internal ClinicSafeAI research notes, supplied text attachment: local processing, desktop review,
OpenMed/Presidio/GLiNER, competitors and tests.
[R1] Piixie https://piixie.ai/docs/ and https://piixie.ai/docs/reference/privacy/
[R2] OpenMed https://openmed.life/docs/
[R3] Presidio https://github.com/data-privacy-stack/presidio and
https://data-privacy-stack.github.io/presidio/
[R4] HHS https://www.hhs.gov/hipaa/for-professionals/special-topics/de-identification/index.html
[R5] NVIDIA https://huggingface.co/nvidia/gliner-PII
Note: Verification note: Public documentation was reviewed on November 5, 2026. Vendor feature
descriptions are claims, not independent performance validation.

```
