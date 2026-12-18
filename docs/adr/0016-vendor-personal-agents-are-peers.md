# 0016. Vendor personal agents are peers: we are the cross-vendor control plane

- Status: Accepted (2026-12-18; team decision under the owner's 48-hour rule, design meeting notes in [docs/meetings/2026-12-18-vendor-personal-agents.md](../meetings/2026-12-18-vendor-personal-agents.md))
- Refines: [0012](0012-own-ui-and-north-star.md) (share metric), [0014](0014-vendor-native-first.md) (secretary scope, ledger)

## Context

The owner asked how the strategy should change given the newest consumer AI products (survey 2026-12-18; sources below). Coding tools were covered in ADR 0014.

Between September and December 2026 every large vendor shipped a **personal agent**: one continuous conversation, background work on a vendor-run cloud computer, proactive briefings and alerts, the vendor's own memory and connectors, and approval taps before sending or paying.

- **ChatGPT dots**: on Plus worldwide since 2026-12-02 (openai.com). Plus has "temporarily extended usage"; Codex or Work tasks a dot starts count toward the plan allowance, which is shared with Codex (ADR 0014). Whether a dot's own background tasks count is not stated.
- **Claude Duet**: research preview since 2026-10-21, US only, Pro/Max waitlist. Shares Claude memory, skills and connectors; background work counts toward plan limits. Claude also added voice-triggered tasks on Pro (2026-12-17). Claude chat and Cowork share memory since 2026-08-25.
- **Gemini agent**: free "Agent" tab since 2026-12-14 in the US, Canada, Australia and South Korea only; more countries "early next year".
- **Meta Muse**: personal agent since 2026-09; a native Windows app on 2026-12-15 (secondary source). No API.
- **Hermes Agent 1.0** (2026-12-08, secondary source): desktop and web apps, hosted cloud from about US$20 a month. Feeds the Hermes evaluation (#62); nothing changes here.

None of them dispatches across vendors, keeps a private/general boundary that the owner controls, or lets the owner configure the routing. Each one draws on the same subscription pools our router manages.

## Decision

1. **Position: cross-vendor control plane, not a life-admin agent.** We do not build booking, price watching, phone calls, purchases or richer morning briefs. Life admin goes to the vendors' agents (dots is already in the owner's Plus). The secretary keeps only project work (phone intake, project follow-up, reminders). Sunset trigger: if dots reliably does the same project follow-up for a week without using more quota, the secretary is retired.
2. **Ledger.** Vendor-agent use is the owner's use. We record only what we can measure (for example Codex/Work tasks a dot starts, visible in the shared pool). Dots' own background tasks and Duet are marked unmeasurable. An unknown pool reading still never dispatches (ADR 0003). The weekly review adds one question: did vendor agents drain the pool this week? Reserves stay at ChatGPT 20% and Claude 30%; they change only after a week of real data, not under the 48-hour rule.
3. **Private boundary.** Vendor apps' memories and connectors are outside our private scope ([data-boundary.md](../data-boundary.md)). Accounts used for private matters are not connected to dots or any other vendor agent.
4. **UI.** The vendors converged on one continuous thread, task cards, one-tap approvals and an activity view. That is already ADR 0012's first slice; no scope is added. Voice stays in the vendors' apps.
5. **Metrics.** The secondary share-of-use metric (ADR 0012, demoted by 0013) excludes vendor personal agents, as it already excludes Claude Code. New weekly **value test**: count tasks the platform completed that no single vendor could (cross-vendor review, switching vendors when one pool is low, private isolation). Zero for a whole month triggers a review of whether the platform is worth maintaining.
6. **Watch, not adopted:** Gemini agent (not offered in the owner's assumed region), Muse (no API), Claude Duet (US waitlist), "Sign in with Claude" for plugins (beta 2026-12-16; whether it allows third-party use of plan limits is unknown). Every subscription-login route follows ADR 0014's vendor-terms rule, with `auto_dispatch` per account as the kill switch.

## Consequences

- Less to build; the platform's value now rests on the value test, which makes it measurable for the portfolio.
- The shared ChatGPT pool can be drained by work we cannot see. The reserve and the unknown-means-stop rule are the guard; the real size of the effect needs laptop data.
- The owner's region (Taiwan) is an assumption, not verified. Region-based verdicts are rechecked when Gemini's agent expands.
- Unverified: whether OpenClaw's ChatGPT-login calls write to ChatGPT memory (laptop check); dots availability and Plus quota size in Taiwan; Hermes' subscription login status; scope of "Sign in with Claude"; Muse Windows pricing.

## Sources

- dots: https://openai.com/index/bringing-dots-to-more-people-in-chatgpt/ · https://techcrunch.com/2026/12/02/openai-rolls-out-dots-agent-to-chatgpt-plus/
- ChatGPT December updates (secondary): https://releasebot.io/updates/openai/chatgpt
- Claude Duet: https://9to5mac.com/2026/10/21/anthropic-takes-on-chatgpt-dots-and-meta-muse-with-claude-duet/
- Claude voice tasks: https://techcrunch.com/2026/12/17/claude-will-now-let-you-trigger-tasks-and-write-emails-by-voice/ · Claude December updates (secondary): https://releasebot.io/updates/anthropic/claude
- Claude shared memory: https://techcrunch.com/2026/08/25/claude-cowork-finally-remembers-what-you-told-the-app-in-chat/
- Gemini agent: https://9to5google.com/2026/12/14/gemini-app-agent/
- Meta Muse: https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/ · Windows app (secondary): https://letsdatascience.com/news/meta-releases-muse-ai-agent-as-native-windows-app-a3ecab6f
- Hermes 1.0 (secondary): https://magica.com/news/nous-research-hermes-agent-1-desktop-web-cloud
