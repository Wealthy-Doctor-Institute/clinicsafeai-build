## Summary

<!-- What changed and why, in two or three sentences. -->

## Workstream

- [ ] Dev 1: privacy engine (`deid/`)
- [ ] Dev 2: document processing (`documents/`)
- [ ] Dev 3: UI and workflow (`app/`)
- [ ] Contract change (`contracts/`): separate pull request, `CONTRACT_VERSION` bumped, all three owners approve

## Requirement IDs

<!-- From docs/design/PHASE1_SPEC.md, for example R2.3, SEC-4, M1. -->

## Checklist

- [ ] Uses synthetic data only (code, tests, fixtures, screenshots, this description)
- [ ] All `CLAUDE.md` invariants still hold; none weakened
- [ ] Tests added or updated first for any change to detection, transformation, gate, vault or export
- [ ] No new log or audit field, or a test proves it carries no PHI
- [ ] No new network call in the engine
- [ ] Dependencies and model revisions pinned
- [ ] `python -m pytest -q` passes locally
- [ ] Docs updated if behaviour or a decision changed (`docs/design/`)

## Reviewer notes

<!-- Anything the reviewer should check by hand. -->
