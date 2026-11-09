# contracts/: shared interfaces and schemas

Owned jointly by all three workstreams. Everything that crosses a workstream boundary is defined here once and imported everywhere else.

| File | Defines | Spec |
|---|---|---|
| `document.py` | `CanonicalDocument`, `ContentUnit`, `Locator` (Dev 2 produces, Dev 1 consumes) | Section 6, R3 |
| `findings.py` | `Finding`, `DocumentResult`, categories, Safe Harbor identifiers (A)-(R), tokenized categories | Sections 6, 9.1 |
| `jobs.py` | `JobState`, `GateState`, allowed transitions | R4.5, section 6 |
| `interfaces.py` | `DocumentAdapter`, `ExportWriter` (Dev 2), `PrivacyEngine`, `TokenVault` (Dev 1) | Sections 3-5 |
| `schemas/report.schema.json` | Report JSON (JSON Schema 2020-12), usable from Python and TypeScript | Section 8, R6 |
| `api/openapi.yaml` | Local engine HTTP API between the UI and the engine service | Section 10 |
| `examples/` | Synthetic examples that must validate against the schemas | Tests |

## Rules for changing a contract

1. A contract change gets its own pull request; do not mix it with implementation.
2. Bump `CONTRACT_VERSION` in `__init__.py` (semantic versioning: breaking change = minor bump while below 1.0).
3. Update the schema, the example and `tests/contracts/` in the same pull request.
4. All three workstream owners approve (enforced by CODEOWNERS once handles are filled in).
5. No PHI in examples or tests: synthetic values only.

## Dependencies

Standard library only, so every workstream can import contracts without pulling in models or UI tooling. Schema validation in tests uses `jsonschema` and `PyYAML` (see `requirements-dev.txt`).
