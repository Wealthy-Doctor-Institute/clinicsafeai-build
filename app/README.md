# app/: UI and workflow (Dev 3)

Everything the physician touches and everything that ties the workstreams together at run time.

## Layout

```
app/
  engine/       Starlette service implementing contracts/api/openapi.yaml: jobs, state machine,
                calls documents/ (adapters, export) and deid/ (PrivacyEngine, TokenVault), audit
  ui/           React + TypeScript (Vite): Home, Review (two panes + report), Restore names, Help
  desktop/      Tauri 2 shell; starts the frozen engine as a sidecar on 127.0.0.1 with a per-launch token
  packaging/    PyInstaller spec, Windows service and macOS launchd files, CI build workflows, signing
```

## Responsibilities

| Item | Requirement | Contract |
|---|---|---|
| Engine service, job state machine, per-call audit | R4.5, R4.6, spec 10 | `openapi.yaml`, `JobState` |
| Review screen: highlighted original, redacted pane, linked selection, corrections | R2.1-R2.9 | `/jobs/{id}/view` |
| Approval, export flow, AI-service reminder, clipboard note | R5.1, R5.6, R5.7 | `/approve`, `/export` |
| Report rendering on screen; summary PDF and HTML | R6 | `report.schema.json` |
| Restore names screen | R7.2, R7.3 | `/restore` |
| HIPAA methodology page | R8.1 | Content from the evaluation document |
| Installers, desktop and server modes, updates, licence, support file | R1, R9 | Spec 14 |
| Plain-language wording | Spec 7.3 | None |

## Acceptance

Milestone M1 (engine service), M4 (UI and report) and M5 (packaging) in `docs/design/PHASE1_SPEC.md`.
