# 0017. Zero-based 2027 strategy: evidence-backed work across vendors within subscription limits

- Status: Accepted (2026-12-19). The owner chose the one-window option, and the technical parts follow the owner's 48-hour rule.
- Amended by: [0021](0021-compare-windows-on-chat-research-and-use.md) (Hermes), [0025](0025-chat-inside-the-phone-panel.md) and [0027](0027-one-stream-per-space-short-sessions-behind.md) (chat, spaces and cards in our own panel), [0024](0024-phone-panel-looks-first.md) (panel in December, not April)
- Amends: [0012](0012-own-ui-and-north-star.md) (UI scope), [0013](0013-reliability-first-and-delivery-metric.md) (Hermes A/B timing), [0016](0016-vendor-personal-agents-are-peers.md) (headline positioning)

## Context

The owner asked the team to plan the product's future **from zero**, ignoring sunk cost. As of December 2026 (sources in ADR 0016):

- Every large vendor ships a single-window personal agent: ChatGPT dots, Claude Duet, Gemini agent, Meta Muse.
- Subscriptions are becoming portable. OpenAI's official page lists OpenClaw and Hermes Agent as apps that can use a ChatGPT plan. Claude's plan login works in third-party apps.
- Open-source agent runtimes are commoditised: OpenClaw, Hermes, goose and others.
- Vendor memories are silos, and quotas are shared and complex.

The team met with three independent reviewers. All three said "accept with changes".

| Reviewer | Model |
| --- | --- |
| PO advocate | Claude Sonnet |
| Architect/skeptic | Claude Sonnet; checked OpenClaw and Hermes docs on the web |
| Cross-vendor reviewer (ADR 0005) | GPT: Codex CLI 0.174.0, gpt-6.3-astra, read-only on the owner's laptop |

The full write-up is in Traditional Chinese, in the private project files: `reviews/zero-based-strategy-2027.md`.

## Decision

1. **Product.** An owner-controlled layer that delivers evidence-backed work across vendors within the owner's subscription limits. **Verified delivery is the headline.** It is measured by the ADR 0013 primary metric. Quota routing and owner-held memory support it. We build no agent runtime and no life-admin features.
2. **Evidence.** Executable acceptance tests come first. A second vendor's review supplements them; it is never evidence on its own. Every task keeps an auditable decision history.
3. **Quota routing is conservative.** Each reading carries its freshness and confidence. There is no difficulty prediction in v1, and we never claim a reservation is guaranteed. Per-app caps are ceilings, and the owner's own use of the vendor apps can consume any reserve. The router runs per turn through OpenClaw's `before_model_resolve` hook, with the policy logic kept separate from the hook.
   - When the router fails, the owner's own chat turns fall back to a configured default model.
   - Platform-initiated work still never dispatches on unknown quota (ADR 0003).
   - Retries, subagents and background jobs must pass through the router too.
4. **Memory.** The owner's Markdown files are the source of truth.
   - They are injected **one way**, read-only, into the runtime.
   - Memory the runtime writes is only a proposal until the owner accepts it.
   - Only subsets the owner explicitly permits are exported.
   - Two agents are not a security boundary by themselves, so isolation tests are required.
   - Any private-memory disclosure suspends all automation.
5. **Runtime.** OpenClaw. Hermes is deferred until we hit a concrete OpenClaw limitation; as of 2026-12-18 its docs show no hook for changing the main model. The February A/B from ADR 0013 is cancelled. A mock adapter in the tests keeps the policy layer independent of the runtime. The GPT reviewer chose OpenClaw only after reading our test history, so the choice is rechecked at the Q2 review.
6. **Customization** stays the top principle. v1 exposes settings only for the rules above, each with a sensible default.
7. **Roadmap.**
   - January: a read-only study of which quotas are readable, and one MLAS task verified end to end.
   - February and March: the per-turn router, privacy isolation tests, and four weeks of real use. An optional small CLI/plugin release in March.
   - April to June: the owner's phone panel (quota, approvals, tasks, settings, theme). A public release only with evidence of value, then the Q2 review.
8. **Stop and pivot rules.**
   - If two vendors still give no reliable quota data after January, switch to advisory routing only.
   - After eight weeks, stop expanding unless at least ten comparable tasks show gains over a single-vendor baseline: time saved, fewer interruptions or more defects caught.
   - If the value test (ADR 0016) counts zero for a month, scale down.
   - If quotas stop being a constraint, downgrade the router.
   - If a vendor ships cross-vendor routing or a quota API, adopt it.
   - Each vendor needs a terms check before `auto_dispatch` is switched on.
9. **Budget.** Unchanged. Base subscriptions are ChatGPT Plus and Claude Pro. The January cloud trial was already approved. Anything else (Hermes Cloud, paid APIs, more hosting) needs the owner's yes. ChatGPT's "let apps use credits" option stays off.

## Owner decision (2026-12-19)

**One window:** a themed OpenClaw chat UI plus our own small, cute phone panel (quota, approvals, tasks, settings, theme) in April to June. The full custom chat UI is reconsidered at the Q2 review. The owner chose this on the decision card; the alternative was to build the full custom chat UI first.

## Consequences

- Less to build in the first half of 2027. The portfolio story is one independently verified project completed under real subscription limits, with an auditable decision history.
- Unverified:
  - OpenClaw hook timing and error behaviour.
  - Whether Taiwan accounts can use third-party plan login and dots.
  - Whether automated cross-subscription dispatch fits each vendor's terms.
  - The OpenAI help pages the GPT reviewer cited; they were not rechecked by the lead.

## Update (2026-12-26)

The product, the evidence rule, the runtime and the stop rules stand. The calendar was overtaken:

| Planned | What happened |
| --- | --- |
| January: which quotas can be read | Done 12-23 ([0022](0022-measure-readability-and-advise.md)). In the three days to 12-25, ChatGPT and Claude were read 97% of the time and Muse never, so automatic dispatch stays allowed |
| January: one task verified end to end | One real task was checked by our gate and accepted on 12-22, in the project chat. The whole way from the phone, a second task and the failure drills are open |
| February: router on every chat turn | On since 12-24 for general chats without a hand-picked model. The owner's main chat has one, so it is not routed |
| February and March: four weeks of real use | Not started as a measured period; it falls inside the eight weeks below |
| February: privacy tests | The memory search test passed on 12-13. Reading private transcripts through session tools is untested (#48) |
| April to June: phone panel | Running since 12-25, with chat since 12-26 |
| Q2 review: a full chat UI of our own? | Mostly answered by use: chat, spaces and cards are being built into the panel step by step. What is left for Q2 is whether the panel replaces OpenClaw's page on the computer too |

- **The eight weeks of point 8 had no start date.** The team takes 2026-12-24, when the router began to choose, so they end on 2027-02-18; the owner can move it. None of the ten comparable tasks counts yet: the delivery of 12-22 came before the window and was not compared with a single vendor.
- **Known gap in point 3:** retries, subagents and scheduled jobs do not pass through the router yet (#153).
- Point 4 as carried out in 0028: what the owner says is saved at once with the owner's words; only what the runtime concludes by itself is a proposal.
- **Risk: building has outrun use.** The panel, cards, memory and skills came within a few days, and little of it has been used on a real phone. The ten comparable tasks come from use, not from more parts. The owner sets the pace; this records the trade.
