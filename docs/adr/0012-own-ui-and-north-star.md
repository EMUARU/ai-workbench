# 0012. Build our own UI over the OpenClaw gateway; one north-star metric

- Status: **Superseded** (2026-12-19). The metric was replaced by [0013](0013-reliability-first-and-delivery-metric.md); the UI scope was replaced by [0017](0017-zero-based-2027-strategy.md): a themed OpenClaw chat UI plus our own small phone panel (April to June), and the full custom chat UI is reconsidered at the Q2 review. Parts have since returned by their own decisions: chat in the panel ([0025](0025-chat-inside-the-phone-panel.md)), spaces and cards ([0027](0027-one-stream-per-space-short-sessions-behind.md)).
- Kept for history. The plan below is not current.

## Context

OpenClaw's built-in web UI did not meet the owner's bar (elegant, minimal, friendly, phone-first). Forking an existing UI would tie us to its design.

## Decision

- Build a PWA with a thin backend-for-frontend over the gateway WebSocket; borrow ideas (not code forks) from existing OpenClaw UIs.
- Three layouts and six palettes, each light/dark/system, chosen by the user. No mascot in v1.
- Private mode entry is a user setting (fingerprint/PIN by default), auto-leave after 15 minutes idle; separation is enforced server-side regardless.
- North-star metric: the platform's share of the owner's total AI use (excluding Claude Code), reviewed weekly.
- First slice: one space with one chat, task cards and a "needs you" list; it must survive reconnects and prove that general chats cannot read private memory.

## Consequences

- More to build and maintain than using the stock UI; the gateway stays unmodified.
- Always-on cloud hosting is trialled for one month in 2027-01 before the UI depends on it.
