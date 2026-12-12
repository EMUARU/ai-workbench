# 0003. Unknown quota never means "go"

- Status: Accepted (2026-12-11)

## Context

Claude Pro's weekly quota ran out three days early once. Quota readings come from different places (OpenClaw for ChatGPT, manual readings for Claude, nothing yet for Muse) and can be missing, stale or past their reset.

## Decision

Automatic dispatch to a provider happens only on a **known, fresh** weekly reading under the stop threshold (default 70%). Missing, unverified, malformed, stale (over 24 hours) or past-reset readings all count as unknown, and unknown means: do not dispatch, tell the owner why. Claude and Muse stay manual until verified. A ledger records missing values as blank and unchecked ones as `unverified`, never as zero.

## Consequences

- Some work waits for the owner that could have run. That is the intended trade: an idle hour is cheaper than a week without Claude.
- The router explains every skip in plain words, so a waiting task always says what it is waiting for (`docs/router.md`).
