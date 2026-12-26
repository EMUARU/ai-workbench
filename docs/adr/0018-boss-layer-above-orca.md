# 0018. Be the owner's boss layer above Orca, not a rebuild of it

- Status: Accepted (2026-12-19; the owner chose this option on a decision card)
- Not started: the laptop trial of Orca and the bot week (see Update)
- Refines: [0014](0014-vendor-native-first.md) (team mode), [0017](0017-zero-based-2027-strategy.md) (roadmap: team mode, phone panel)

## Context

The owner asked the team to look at Orca and said: "I want to build a product that goes beyond it."

Orca ([repo](https://github.com/stablyai/orca), [docs](https://orca.dev/docs)) is an MIT-licensed desktop workspace by Stably AI (YC W22, about 25 people). Version 1.4.313 shipped on 2026-12-17, and it ships almost daily. The team checked its official docs on 2026-12-19:

- It runs many CLI coding agents (Claude Code, Codex, Antigravity, Copilot, Hermes and others) on the owner's own subscriptions. Each agent gets its own git worktree, and Orca adds diff review and commit and PR drafts.
- An experimental orchestration CLI (`orca orchestration`) has runs, tasks, workers, `--json` output and non-zero exit codes on failure. A worker must report exactly once, and a silent exit fails the dispatch.
- Usage tracking covers Claude, Codex, Antigravity, Copilot, Grok, Cursor and others. Orca switches accounts automatically within one provider when an account hits its limit. Switching to another vendor's agent is manual.
- Bots are resident agents with a `MEMORY.md`, schedules, event triggers and connectors (Telegram, Slack, GitHub, Linear, and Google through the owner's own Cloud app). They run only while the computer is awake. **The default permission is Full access.** "Draft mail, don't send" and "merge only when asked" are instructions to the model; the docs say Orca does not enforce them.
- The phone app pairs through Orca's Relay, which needs an Orca sign-in and has no documented end-to-end encryption, or directly over LAN or Tailscale.
- Claude usage is read by polling `api.anthropic.com/api/oauth/usage` with Claude Code's sign-in token. This can be switched off.

The owner chose between two ways of going beyond Orca: rebuild an Orca-like workspace ourselves, or build the layer above it.

## Decision

1. **We are the boss layer above Orca.** Orca manages AI workers; we manage Orca and every subscription for the owner. We do not rebuild worktrees, agent panes, diff review or a coding phone app.
2. **Going beyond Orca is measured** on what it does not do or does not guarantee:
   - cross-vendor automatic dispatch;
   - strong-model quota that lasts until reset;
   - evidence for every delivery, from tests rather than a worker's own "succeeded";
   - outward actions (send, merge, push) blocked by code until the owner agrees;
   - private and general memory kept apart;
   - fewer owner follow-ups and interruptions, counted;
   - the light secretary keeps running with the laptop off, after the January cloud trial.
3. **Team mode (#80) narrows** to glue: an Orca worker finishes, our tests run, evidence is written and the ledger is updated. Orca's orchestration replaces the thin skill's own worker handling, but only after a laptop trial passes.
4. **Orca settings when used:** telemetry off (`ORCA_TELEMETRY_DISABLED=1`), no Relay (direct or Tailscale pairing only), no automatic multi-account rotation, bots on "Ask for approval", non-private repositories only, Claude usage from the status line instead of OAuth polling.
5. **Secretary:** the OpenClaw secretary stays. An Orca bot is trialled **side by side** for one week, on non-private work, with Codex as its agent and Google off. It replaces the OpenClaw secretary only if the counts above are clearly better, and that change would get its own ADR.
6. **Ideas we borrow, not code:** task states with mandatory worker reports for the router's outcomes and the secretary's no-chasing rule; a missing balance reads as unavailable, not zero; spend marked as an estimate; a cheap precheck before a scheduled run spends quota; a scoped device token for phone pairing.
7. **The phone panel** (ADR 0017, April to June) does not steer coding agents. It covers chat, quota, approvals and tasks.

## Consequences

- Less to build, but we depend on a fast-moving product. If Orca changes its CLI or licence, the glue breaks and the team-mode skill falls back to `codex exec --json` / `claude -p` (ADR 0014). The router does not depend on Orca.
- The ADR 0017 headline and runtime (OpenClaw) do not change.
- Unverified: native Windows use, how Orca reads Codex usage, whether Relay is end-to-end encrypted, and whether repository hooks run inside Orca worktrees. The laptop trial checks these.
- The cross-vendor review of this decision (ADR 0005) is still pending.

## Update (2026-12-26)

- **Orca is not installed.** Claude Code and Codex have done the coding directly. The architecture pictures show Orca as planned, not running.
- **Deferred to February**, or earlier when two coding tasks have to run side by side on the laptop. The bot week waits until the reports have become list entries (0026); a comparison with something that is being replaced says nothing.
- Going beyond Orca (point 2) is still the measure. Partly there: the chat model is chosen by quota per turn; outward actions are blocked in code for coding agents and the prep agent, but only by instruction for the chief; memory is separate. Follow-ups and interruptions are not counted yet.
- Rewriting `skills/team-mode` (#80) waits with it. The skill is not in use.
- The cross-vendor review noted as pending was never done. It is done before the Orca trial starts (#80).
