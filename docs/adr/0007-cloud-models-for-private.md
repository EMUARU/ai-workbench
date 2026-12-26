# 0007. Private chats use cloud subscription models, not local models

- Status: Accepted (2026-12-12). Supersedes the "private data only to the local model" rule in the router. That rule remains as an off-by-default option (`private_local_only`), not as the plan. "No local models" is about the model that answers: dictation runs on the laptop since 2026-12-26, with the owner's consent, because speech then never leaves it ([0025](0025-chat-inside-the-phone-panel.md)).

## Context

The first plan sent private content only to a local model on the laptop. The owner prefers not to use local models at all: quality is lower and the laptop is not always on.

## Decision

Private and general chats are two OpenClaw agents with separate memory. Private chats run on the cloud subscriptions (ChatGPT, Claude). Private content never goes to the optional paid lane. `[dispatch] private_local_only = true` restores the old rule for anyone who wants it.

## Consequences

- Separation is enforced by agent workspaces and `scopes audit`, not by where the model runs.
- Private content is now covered by the cloud providers' own data policies.
