# Owner budget controls
Scope: secretary CLI/watch and the local router package only. Gateway sessions, browser actions and external workers are not intercepted.

- `secretary usage`: idempotently writes ChatGPT Plus and Claude Pro US$20 pending-reconciliation subscriptions for the current month. Actual charges replace these rows, never append duplicates.
- Existing hourly watcher attempts OpenClaw provider usage and `muse usage`. Missing provider data becomes an unverified row, not reused percentages. Muse success remains unverified until a tested parser is available.
- Checkin collects a warning when platform spend passes `budget_notice_usd` (set only in the private config), deduplicated by month, respecting existing quiet hours.
- CLI commands write start/end events. Long-running watch writes an end only on exit; each checkin is separately paired.
- `router.policy.can_auto_dispatch` denies missing timestamps, stale readings, or missing per-dispatch refresh evidence. `router.guarded.dispatch` refreshes before executing a supplied callable and logs paired events. No production model executor exists in this repository, so this runner is not a global enforcement claim.
- Claude API in the new guarded runner is denied unconditionally pending verified Workspace/key integration; no API credential was installed or used.
- Rollback: revert the merge commit, then restart only the secretary watcher, not Gateway.
