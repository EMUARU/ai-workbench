# 0024. The phone panel comes early, and its first version only looks

- Status: Accepted (2026-12-25; the owner asked on 2026-12-23 to bring the look forward once the January work was done, and on 2026-12-25 to continue)
- Amended by: [0025](0025-chat-inside-the-phone-panel.md) (point 1: chat and one-tap answers), [0026](0026-the-list-is-changed-from-the-phone.md) (point 1: the list can be changed)
- Amends: [0017](0017-zero-based-2027-strategy.md) (the panel was planned for April to June)

## Context

The owner wants a small, cute, elegant phone window with everything configurable. The records it needs (decisions, delegated work, quota, commitments) already exist. What does not exist is a safe way for a phone page to answer a decision: today the head of staff records an answer after hearing it in the chat, and acts on it in the same turn. An answer written straight to the file would be stored and then nobody would act on it.

## Decision

1. **Look first, read-only.** The page shows the records and never writes. An answer is a ready-made sentence with the exact id, copied into the chat, where the existing standing orders record it and act.
2. **No new dependency and no build step.** Python's standard HTTP server on `127.0.0.1`, plain HTML, CSS and JavaScript. Tailscale Serve brings it to the phone on its own port, so it shares no origin with OpenClaw.
3. **Only the owner's Tailscale login gets in**, checked on every request. Public Funnel traffic carries no login and is refused.
4. **An old number is never shown as current.** Each quota number carries the time it stops being valid, and the phone checks it on every redraw, also offline.
5. **Look settings live on the phone.** They are cosmetic, so they need no write path. Six palettes from the December mock-ups, light, dark or system, text size, quota wording, and the order and visibility of the parts. "Needs you" cannot be hidden. No mascot; the little window is the picture.

## Consequences

- One extra step to answer (paste into the chat) until a write path is designed: it needs its own review of who may answer and how the head of staff learns of it (#63).
- Settings do not follow the owner to another phone.
- Unverified: real phones, Windows, and Serve's headers on the owner's tailnet.

## Update (2026-12-26)

The greeting and the drawing of a window are gone: the owner had no use for them.
