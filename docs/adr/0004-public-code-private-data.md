# 0004. Public code repo, private data repo

- Status: Accepted (2026-12-10); memory boundary added 2026-12-12

## Context

The code is general and worth sharing; the data (memory, ledgers, settings, eval tasks) is personal.

## Decision

Two repositories: this public one for code, templates and docs, and a private `ai-workbench-data` for everything personal. OpenClaw memory stays on the laptop with an encrypted backup to the private repo. The boundary is written down in `docs/data-boundary.md` and enforced by `.gitignore`, a CI path-and-content check, and gitleaks.

## Consequences

- Templates use example values; real values live only in the private repo.
- The CI check found one real leak on its first run (a runtime status file from PR #32), now removed, and the test setup that caused it is fixed.
