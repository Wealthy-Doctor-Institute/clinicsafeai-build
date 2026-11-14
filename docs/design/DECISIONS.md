# Decisions

Status values: **Adopted** (build to it), **Default** (build to it unless the product owner changes it), **Open** (blocked until decided; do not guess). Owner: Xiao unless stated.

| ID | Decision | Status | Choice or default | Affects |
|---|---|---|---|---|
| D-1 | App shape | Default | One app, desktop and clinic-server modes; Tauri 2 shell, pywebview as fallback if the Rust toolchain is unwanted | Spec 4, R1 |
| D-2 | Server-mode sign-in | Open | Options: app-managed accounts with TOTP MFA, or the clinic's directory (for example Microsoft Entra ID) | R1.3, SEC-8 |
| D-3 | Pseudonym (surrogate) mode | Adopted | Removed from product builds; replaced by random vault tokens (`tokenize` mode) | R4.2, SEC-5 |
| D-4 | Code-signing certificates (Apple Developer ID with notarization; Windows code signing) | Open | Default until decided: unsigned test builds | Spec 14 |
| D-5 | Real-note validation sample, authorization and reviewers | Open | Required before production use; synthetic data only until then | M6 |
| D-6 | Azure deployment from v1.1.0 | Default | Out of phase 1 scope; code kept in `infra/` | CLAUDE.md |
| D-7 | Export header line | Default | Off by default; when on, names no clinic, reviewer or patient | R5.5 |
| D-8 | Vault retention period | Open | Must be set at setup; no built-in default | R7.4 |
| D-9 | Server-mode TLS certificate | Open | Options: clinic-provided certificate, or one generated at install and trusted on clinic machines | R1.3, SEC-9 |
| D-10 | Standard BAA between clinics and us | Open (legal) | Recommended, because we install, update and support the app | Evaluation section 7 |
| D-11 | Download formats | Adopted | `.md` default for documents, `.txt` option, `.csv` for CSV input | R5.2 |
| D-12 | Accuracy evidence in report | Adopted | All four: benchmark, confidence, verification, reviewer corrections | R6.3 |
| D-13 | AI services recommended to physicians | Adopted | BAA-covered service even for redacted output: ChatGPT for Clinicians (individual clinicians) or Claude for Healthcare on a HIPAA-enabled Claude Enterprise plan or the Anthropic API; no personal accounts | Spec 7.4 |
| D-14 | Restricted ZIP3 list source | Open | Replace the 2000 Census list with current Census data before release; owner to confirm data source | SEC-6 |
| D-15 | Repository structure | Adopted | One repository, three workstream folders (`deid/` Dev 1, `documents/` Dev 2, `app/` Dev 3) plus shared `contracts/` and integration tests; team feedback 2026-11-09 | Spec 4.1, WORKSTREAMS.md |
| D-16 | Name variants within a document | Proposed | Linked to the full name found in the same document, so each person gets one token and Restore names returns the full name; a part shared by two names is replaced but linked to neither; a doctor is never linked to a patient or relative; parts that are common words become review items (`deid/names.py`) | Spec 9.2 |
| D-17 | Two patients with the same full name | Open | Phase 1 default: the same token across documents (vault lookup by full name), so per-patient deletion removes both patients' documents. Alternative: tokens per document, linked across documents only when the reviewer confirms it is the same patient | Spec 9.2, R7.5 |
