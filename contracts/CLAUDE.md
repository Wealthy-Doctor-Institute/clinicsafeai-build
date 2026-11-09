# contracts/: guidance for coding sessions

- This folder is the shared boundary between Dev 1 (`deid/`), Dev 2 (`documents/`) and Dev 3 (`app/`). Treat every edit here as a contract change.
- Never edit contracts as a side effect of implementation work. If an implementation needs a contract change, stop, propose it, and open a separate pull request following `README.md`.
- Keep this package standard-library only. No imports from `deid`, `documents` or `app`.
- Field names follow `docs/design/PHASE1_SPEC.md` sections 6, 8 and 10; if they disagree, the spec wins and both are updated together.
- Run `python -m pytest -q tests/contracts` after any change.
