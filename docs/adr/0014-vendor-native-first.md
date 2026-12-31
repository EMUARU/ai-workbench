# 0014. Use vendor-native agent features first; self-build only the cross-vendor layer

- Status: Accepted (2026-12-18; owner approved the strategy, design meeting notes in [docs/meetings/2026-12-18-vendor-native-first.md](../meetings/2026-12-18-vendor-native-first.md))
- Refines: [0002](0002-self-build-only-three-things.md) (scope of the three self-built parts)
- Refined by: [0016](0016-vendor-personal-agents-are-peers.md) (secretary scope, ledger), [0018](0018-boss-layer-above-orca.md) (team mode), [0029](0029-agents-and-skills.md) (point 6: skills)

## Context

The owner asked for the strongest current AI development tools to be compared with what we are building, and for the strategy to be adjusted to match. In the survey (2026-12-18; sources below):

- Each vendor is now strong **inside its own product**. Codex has multi-agent threads, automations, cloud tasks that scripts can start (`codex exec --cloud`, CLI 0.175.0, 12/9), first subagent support in `codex exec` (activity in `--json` 12/15, flags 12/17; not yet documented in detail), and automatic code review listed under Plus on the pricing page. Claude Code has subagents, cloud scheduled tasks (on Pro; they run with the laptop off and count against Claude limits) and Remote Control.
- From December 2026, ChatGPT chats and Codex share **one** usage allowance on Plus. Instant chats are exempt. OpenAI has not published the sizes of the windows.
- No tool does what our three parts do: dispatch work across **several subscriptions** by difficulty and remaining quota, keep a reserve for the owner, keep private and general memory apart, and let the owner configure all of it. OpenUsage (MIT, macOS only) reads many vendors' quotas but does not dispatch. Cursor, now Grok Build since 2026-11-30, bills third-party models at API list price, so it does not fit the subscriptions-first rule.

> **Rechecked 2026-12-31.** One part of the third point above no longer holds: for coding work, choosing a subscription by remaining quota is no longer ours alone. Several small open-source tools now pick between subscriptions by remaining quota and pace: [AgentCompass-Router](https://github.com/akiiwa-games/AgentCompass-Router), [open-agent-router](https://github.com/bugsend/open-agent-router) and [claudeberg](https://github.com/gmelaccio02/claudeberg) (all MIT). Their pages were read; none was installed. We found none that covers ordinary chat, stops when a quota is unknown, and keeps private and general memory apart. Under ADR 0002 they are tried together with Orca (#80) before we write more dispatch code for coding.

## Decision

1. **Invest** in the cross-vendor layer: router (quota ledger plus dispatch), the private/general split, and owner configuration.
2. **Team mode stays thin.** Our skill decides *who* does a task and *who reviews it* (a different vendor, ADR 0005). Inside one vendor we call its own agent (`codex exec --json`, `claude -p`, or OpenClaw's ACP harness) and let it use its own subagents. We do not write our own orchestration engine. Every call, including `codex exec --cloud`, goes through the router first and is recorded in the ledger. Codex's automatic review is tried as an *extra* reviewer: it never counts as the cross-vendor review of Codex-authored work (ADR 0005).
3. **ChatGPT and Codex are one account** in the ledger and router (the alias already exists). Because the owner's own ChatGPT chats now drain the same pool as the platform's Codex work and the secretary, the ChatGPT account gets an owner reserve: default `reserve_pct = 20` with the stop at 70, so the platform stops at 50% of the week. It stays `standard` tier without pacing (pacing remains for strong accounts, ADR 0010). The owner can change both numbers in `router.toml`; the default also applies when the file is missing. The reserve reads the whole pool, so the owner's own use also shrinks the platform's share. That is the conservative side.
4. **Usage probes:** before writing a new probe for a vendor, check OpenUsage's MIT-licensed probe for that vendor and port it with attribution. OpenUsage itself is a macOS app, so on the Windows laptop this means porting code, not installing it.
5. **The secretary stays on ChatGPT quota on the laptop** (default, owner-configurable). Its use counts as platform use. Claude cloud scheduled tasks are not used for routine check-ins, because Claude quota is the scarcest and is kept for the owner's own work.
6. **Automatic skill discovery** (reference §4.6, auto part) moves to phase 2. Manual registration and the security scan stay.
7. **The January cloud trial hosts light services only** (gateway, UI backend, secretary). Heavy coding runs in the vendors' clouds (Codex cloud tasks) or on the laptop. The host size is chosen from measured load, not set in advance, within the trial budget already approved (host about US$18–22 a month). If the trial would cost more, it stops and the owner is asked first. Moving heavy work to Codex cloud tasks waits for evidence that they do not starve the owner's own ChatGPT use.
8. **Not adopted:** Grok Build (ex-Cursor), GitHub Copilot, Devin Desktop (ex-Windsurf). Google Antigravity CLI is only an optional experiment after February: its terms allow calling the unmodified CLI as a subagent, but its usage limits draw complaints.

## Consequences

- Less code of our own to maintain. In return we depend on vendor features that change often, so the weekly policy check also covers the Codex and Claude Code changelogs.
- If a vendor retires a feature we call, the team-mode skill falls back to running the task without that vendor's subagents. The router is not affected.
- **Vendor terms.** We only drive each vendor's own official client (Codex CLI, Claude Code, OpenClaw with the officially allowed ChatGPT login and Claude's plan login) with the owner's own accounts. Nothing is pooled, shared or proxied. This was verified for OpenAI's OpenClaw login (2026-05-02) and for Claude's plan login in third-party apps (support article 15036540, 2026-12-10). If a vendor changes its terms, the router's `auto_dispatch` switch for that account is the kill switch, and the weekly policy check looks for exactly this.
- The weekly policy check gains the Codex and Claude Code changelogs, owned by the secretary's weekly review.
- Unverified: whether `openclaw status --usage` still reports the shared ChatGPT/Codex pool correctly; whether Codex cloud tasks count against the same pool; whether ChatGPT's per-app limit for OpenClaw still exists under the shared allowance. These need laptop checks before the router relies on them.

## Sources

- Codex changelog: https://learn.chatgpt.com/docs/changelog · pricing: https://developers.openai.com/codex/pricing · usage limits: https://help.openai.com/en/articles/11369540-codex-usage-limits
- Shared limits: https://thenewstack.io/openai-chatgpt-codex-shared-limits/
- Claude Code cloud scheduled tasks: https://code.claude.com/docs/en/routines
- OpenUsage: https://github.com/robinebers/openusage
- Grok Build: https://startupfortune.com/cursor-is-now-grok-build-as-spacex-folds-its-coding-app-into-grok/
- Antigravity terms: https://infoworld.com/article/4255695/google-limits-antigravity-bans-to-the-coding-tool-spells-out-banned-agent-setups.html

## Update (2026-12-26)

- Point 4 is finished (#79): no OpenUsage probe was ported. ChatGPT and Claude are read through OpenClaw, with Claude Code's own report as the backup for Claude. Muse gave no number in any of the last three days' readings.
- Point 5: the scheduled reports run on ChatGPT and fall back to Claude when it is used up ([0032](0032-one-agent-whoever-answers.md)).
- **The weekly check of vendor terms and changelogs was never built.** It was given to the weekly review, which does not contain it and is about to end (0026). It becomes a repeating entry on the team's side of the list (#152).
