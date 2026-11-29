# app/: guidance for coding sessions (Dev 3)

- The UI talks to the engine only through `contracts/api/openapi.yaml`. If the UI needs something the API lacks, propose a contract change; do not add undocumented endpoints.
- `app/engine` calls `documents/` and `deid/` only through the protocols in `contracts/interfaces.py`.
- Never log, cache or persist responses marked `x-contains-phi` (`/view`, `/restore`, detailed report). Audit events use the allow-listed fields in `deid/audit.py` only.
- Desktop mode binds to 127.0.0.1 with a per-launch bearer token; server mode refuses to start without TLS and authentication (CLAUDE.md invariant 10).
- Physician-facing text follows spec section 7.3: "Needs your check", "Ready to share", "Can't be shared yet"; never "HIPAA compliant" or "de-identified".
- Downloads are re-scanned through `PrivacyEngine.rescan_export` before bytes are returned; on any finding, return 409 and move the job back to review.
- The service is plain Starlette on Uvicorn; do not add FastAPI or any package that bundles telemetry (see `docs/design/REFERENCES.md`). Uploads must stay in memory, invalid input is never echoed in a response, and every call writes exactly one audit event.
- Run `python -m pytest -q tests/app tests/contracts tests/integration` before opening a pull request; UI tests run with Playwright once `app/ui` exists.
