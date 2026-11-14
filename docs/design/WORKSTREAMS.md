# Workstreams

Three workstreams share one repository, one set of contracts and one integration test suite (decision D-15, from team feedback 2026-11-09).

| Workstream | Folder | Owns | Implements | Consumes | Milestones |
|---|---|---|---|---|---|
| Dev 1: Privacy engine | `deid/` | Detection, adjudication, transforms (Safe Harbor, `tokenize`), verification, release gate, audit, model integrity, token vault (`deid/vault/`), report data, benchmark | `PrivacyEngine`, `TokenVault` | `CanonicalDocument` | M1 (engine side), M3, M4 (report data), M6 |
| Dev 2: Document processing | `documents/` | TXT, CSV, DOCX, PDF adapters; hidden-content inventory; export writers and neutral names; synthetic fixture generator | `DocumentAdapter`, `ExportWriter` | `DocumentResult` | M2, M6 |
| Dev 3: UI and workflow | `app/` | Engine service (`app/engine`), job state machine, review UI (`app/ui`), report rendering, Restore names screen, desktop shell (`app/desktop`), packaging and updates (`app/packaging`) | `contracts/api/openapi.yaml` (server side) | All protocols | M1 (service side), M4, M5, M6 |
| Shared | `contracts/`, `tests/contracts/`, `tests/integration/` | Data types, protocols, schemas, API, contract and integration tests | | | M0 |

## How the pieces connect

The full map of steps, functions, files and dependencies, with diagrams, is in `DATAFLOW.md`. In short:

```
file bytes -> documents.<Format>Adapter.read() -> CanonicalDocument
           -> deid PrivacyEngine.process_document() -> DocumentResult (findings, redacted units, gate)
           -> app/engine: review decisions -> PrivacyEngine.apply_decision() / add_finding()
           -> approve -> documents.ExportWriter.write() -> bytes
           -> PrivacyEngine.rescan_export(bytes) -> no findings -> download with neutral name
AI answer  -> app/engine /restore -> deid TokenVault.restore()
```

## Working rules

1. **Contracts first.** Code against `contracts/`. A needed change is its own pull request with all three owners approving (`contracts/README.md`).
2. **No cross-imports between workstream folders.** `deid/` and `documents/` never import each other or `app/`; only `app/engine` wires them together, and only through the protocols.
3. **Integration tests are the meeting point.** `tests/integration/` starts with reference stand-ins; each workstream replaces its stand-in with the real implementation in its milestone pull request, keeping the assertions.
4. **One workstream per pull request** where possible; the pull request template asks which.
5. **Branch names:** `dev1/<topic>`, `dev2/<topic>`, `dev3/<topic>`, `contracts/<topic>`.
6. **Code owners:** `.github/CODEOWNERS` lists the owner of each folder so reviews route automatically. For phase 1 one owner holds all three workstream roles; update the file when a workstream gets its own owner.
7. **Nested guidance:** each workstream folder has its own `CLAUDE.md`, which Claude Code reads in addition to the root `CLAUDE.md` when working in that folder.
