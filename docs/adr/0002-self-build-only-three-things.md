# 0002. Self-build only three things; built-ins must pass a real test first

- Status: Accepted (2026-12-11). Refined by [0014](0014-vendor-native-first.md) (what the three parts are), [0018](0018-boss-layer-above-orca.md) (team mode becomes glue around Orca), [0025](0025-chat-inside-the-phone-panel.md) (phone panel) and [0028](0028-one-line-per-fact.md) (memory).

## Context

A survey of open-source tools (OpenClaw, promptfoo, LiteLLM, 9Router/OmniRoute, CodexBar) showed that OpenClaw already covers account rotation, in-provider failover, tiered memory, subagents, ACP harnesses, auto-update and external-content marking. Writing these again would cost time and add bugs.

## Decision

Build only what no existing tool does:

1. a **cross-provider** quota ledger and dispatch rules (`src/ai_workbench/router/`);
2. **our own eval tasks**, run by promptfoo's OpenClaw provider;
3. a **team-mode workflow** skill wiring OpenClaw subagents, ACP and codex-plugin-cc. Refined by [0014](0014-vendor-native-first.md): the skill stays thin and calls each vendor's own agent.

Every built-in feature we rely on must first pass a real test on the laptop. If it fails, replace it with another existing tool, and only write our own as a last resort. Results are tracked in the reference doc's test table.

Proxies that relay subscription sign-ins (9Router, OmniRoute) are not used: unclear terms, ban risk.

## Consequences

- Two built-ins have already been replaced after failing: web push (ADR 0006) and `openclaw doctor --fix`, which hung on the laptop (replaced by `ai_workbench.doctor`).
- Usage reading is also a built-in: OpenClaw cannot read Claude usage with a setup-token sign-in (verified 2026-12-12, `docs/usage.md`), so Claude readings are recorded by hand until the sign-in changes.

## Update (2026-12-26)

- **The rule stands, the count does not.** "Only three things" no longer describes the repository. What we build now: router and ledger, evidence for deliveries, the private/general split, the secretary, the doctor, the phone panel, and memory. The test for adding a part is unchanged: a built-in failed a real test, or nothing existing does it.
- A third built-in was replaced after failing: OpenClaw's memory, which could not find Chinese (0028).
- Claude's usage is no longer recorded by hand. The laptop reads it every half hour, with Claude Code's own report as a second way (`docs/usage.md`).
