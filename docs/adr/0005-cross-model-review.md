# 0005. Every change is reviewed by a different model

- Status: Accepted (2026-12-10)

## Context

Most code here is written by AI models. A model reviewing its own output tends to repeat its own blind spots.

## Decision

Issue → branch → pull request → CI → review by a **different** model → squash merge by the owner, or by the team when the owner has approved it (per PR or standing, see [process](../process.md)). Claude's work is reviewed by Codex or GPT and the other way round. At most two rounds; unresolved disagreement is written into the PR for the owner. The router enforces the same rule for automatic reviews (`review --author`), and the team-mode skill describes the full loop.

## Consequences

- Every PR lists its author model, reviewer model, what was verified (with the test or command) and what is still unverified.
- When the other model is not reachable (for example in a cloud session), an independent review by a fresh agent without the author's context is done first and the cross-model review is listed as pending.
