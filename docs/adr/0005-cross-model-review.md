# 0005. Every change is reviewed by a different model

- Status: Accepted (2026-12-10). Exception added 2026-12-25 by the owner: a second Claude may review when GPT's allowance is short (see Update).

## Context

Most code here is written by AI models. A model reviewing its own output tends to repeat its own blind spots.

## Decision

Issue → branch → pull request → CI → review by a **different** model → squash merge by the owner, or by the team when the owner has approved it (per PR or standing, see [process](../process.md)). Claude's work is reviewed by Codex or GPT and the other way round. At most two rounds; unresolved disagreement is written into the PR for the owner. The router enforces the same rule for automatic reviews (`review --author`), and the team-mode skill describes the full loop.

## Consequences

- Every PR lists its author model, reviewer model, what was verified (with the test or command) and what is still unverified.
- When the other model is not reachable (for example in a cloud session), an independent review by a fresh agent without the author's context is done first and the cross-model review is listed as pending.

## Update (2026-12-26)

The owner on 2026-12-25: 「GPT不夠時你可以用另一個CLUDE審查」 (when GPT is short you may use another Claude to review).

- A review by the other vendor stays the first choice. When GPT's allowance is short, a second Claude counts as the review of Claude's work. As the team reads it, we then merge without waiting for the reset; this replaces "listed as pending" above for that case.
- The second Claude must be independent: a new session that gets the change and the acceptance criteria, not the author's reasoning.
- The PR says which kind of review it had. "Reviewed by a second Claude" is never written as "cross-vendor".
- What this loses: two Claudes can share a blind spot, which is why this ADR exists. A later look by GPT at the riskiest changes is welcome, but no merge waits for it.
