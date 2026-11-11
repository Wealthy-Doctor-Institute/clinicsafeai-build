# deid/: guidance for coding sessions (Dev 1, privacy engine)

- `deid/` is the PHI core: detection, adjudication, transformation, verification, release gate, audit, model integrity and (from M3) the token vault in `deid/vault/`. It implements `contracts.PrivacyEngine` and `contracts.TokenVault`.
- Do not parse file formats here; accept `contracts.CanonicalDocument` units only. Do not import from `documents/` or `app/`.
- Reuse the v1.1.0 pipeline; do not rewrite detection. Changes planned for phase 1 are listed in spec section 5 (`tokenize` mode, BLOCK state, unit-aware processing, schema rules, current restricted ZIP list, wider integrity checks).
- Tokens come from `secrets` only and are never derived from the identifier (CLAUDE.md invariant 5). Consistency comes from vault lookup.
- Safe Harbor transforms are fixed (invariant 6). The `surrogate` mode stays out of product builds (decision D-3): it loads only when `DEID_RESEARCH_BUILD=1`.
- Models load only through `deid/models.py`: local directory, SHA-256 manifest check, offline flags (invariant 2, SEC-2). Never pass a Hugging Face repository id to a loader, and never set `DEID_DEV_UNVERIFIED_MODELS` outside tests.
- Write the failing test first for any change to detection, transformation, gate, vault or export re-scan, and add a seeded-identifier leak test for any new output path.
- Tests run without model downloads by default (`rules` engine); model-dependent tests are marked and run in the benchmark job.
- Run `python -m pytest -q tests/ -k "not integration"` and then `tests/integration` before opening a pull request.
