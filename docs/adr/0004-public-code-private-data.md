# 0004. Public code repo, private data repo

- Status: Accepted (2026-12-10); memory boundary added 2026-12-12

## Context

The code is general and worth sharing; the data (memory, ledgers, settings, eval tasks) is personal.

## Decision

Two repositories: this public one for code, templates and docs, and a private `ai-workbench-data` for everything personal. OpenClaw memory stays on the laptop with an encrypted backup to the private repo. The boundary is written down in `docs/data-boundary.md` and enforced by `.gitignore`, a CI path-and-content check, and gitleaks.

## Consequences

- Templates use example values; real values live only in the private repo.
- The CI check found one real leak on its first run (a runtime status file from PR #32), now removed, and the test setup that caused it is fixed.

## Update (2026-12-26)

- Since 2026-12-22 the laptop uploads settings, ledgers, incidents and the work record once a day to a branch of the private repo.
- **Built, not on the laptop yet: the encrypted backup of memory ([0031](0031-memory-backup-is-sealed.md)).** Until it is on, neither OpenClaw's memory files nor the new `facts/facts.md` (0028) leaves the laptop, so a dead disk loses them. The issue it belonged to was closed as part of an old week plan. The owner agreed to it on 2026-12-26 (#151, #155).
