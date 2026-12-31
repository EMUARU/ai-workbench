# 0016. Vendor personal agents are peers: we are the cross-vendor control plane

- Status: Accepted (2026-12-18; team decision under the owner's 48-hour rule, design meeting notes in [docs/meetings/2026-12-18-vendor-personal-agents.md](../meetings/2026-12-18-vendor-personal-agents.md))
- Refines: [0012](0012-own-ui-and-north-star.md) (share metric), [0014](0014-vendor-native-first.md) (secretary scope, ledger)
- Amended by: [0017](0017-zero-based-2027-strategy.md) (headline; no Hermes A/B, point 7), [0025](0025-chat-inside-the-phone-panel.md) (point 4: dictation and reading aloud are in the panel)

## Context

The owner asked how the strategy should change given the newest consumer AI products (survey 2026-12-18; sources below). Coding tools were covered in ADR 0014.

Between September and December 2026 every large vendor shipped a **personal agent**: one continuous conversation, background work on a vendor-run cloud computer, proactive briefings and alerts, the vendor's own memory and connectors, and approval taps before sending or paying.

- **ChatGPT dots**: on Plus worldwide since 2026-12-02 (openai.com). Plus has "temporarily extended usage"; Codex or Work tasks a dot starts count toward the plan allowance, which is shared with Codex (ADR 0014). Whether a dot's own background tasks count is not stated.
- **Claude Duet**: research preview since 2026-10-21, US only, Pro/Max waitlist. Shares Claude memory, skills and connectors; background work counts toward plan limits. Claude also added voice-triggered tasks on Pro (2026-12-17). Claude chat and Cowork share memory since 2026-08-25.
- **Gemini agent**: free "Agent" tab since 2026-12-14 in the US, Canada, Australia and South Korea only; more countries "early next year".
- **Meta Muse**: personal agent since 2026-09; a native Windows app on 2026-12-15 (secondary source). No API.
- **Hermes Agent 1.0** (2026-12-08; Windows desktop build in 1.0.2 on 12-10; secondary source): desktop and web apps, background service, hosted cloud from about US$20 a month.
- **Open-source agents on GitHub** (secondary survey, December 2026): OpenClaw (MIT, the largest and most active), Hermes Agent (MIT), nanobot, ZeroClaw, NanoClaw, goose, Agent Zero, AnythingLLM. None of them dispatches by remaining quota across subscriptions or keeps a private/general memory split. The closest prior art is **zeroapi** (MIT, an OpenClaw plugin): it picks a subscription model on every turn through OpenClaw's `before_model_resolve` hook, from static policy only, without quota data.
- **OpenAI's official "use your ChatGPT plan in other apps" page** lists both OpenClaw and Hermes Agent as participating apps. Their requests count against the ChatGPT Work and Codex allowance; each app can be capped at a percentage of weekly usage; an option to let apps spend credits after the plan runs out is off by default.

None of them dispatches across vendors, keeps a private/general boundary that the owner controls, or lets the owner configure the routing. Each one draws on the same subscription pools our router manages.

> **Rechecked 2026-12-31.** The paragraph above is about personal agents, and we found nothing that changes it. Separate coding tools do now choose between subscriptions by quota: see the note in [0014](0014-vendor-native-first.md). Claude Duet is out of preview and offered in Taiwan ([help page](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet)), so point 6's "US waitlist" is out of date. The sunset trigger in point 1 has not been tested yet.

## Decision

1. **Position: cross-vendor control plane, not a life-admin agent.** We do not build booking, price watching, phone calls, purchases or richer morning briefs. Life admin goes to the vendors' agents (dots is already in the owner's Plus). The secretary keeps only project work (phone intake, project follow-up, reminders). Sunset trigger: if dots reliably does the same project follow-up for a week without using more quota, the secretary is retired.
2. **Ledger.** Vendor-agent use is the owner's use. We record only what we can measure (for example Codex/Work tasks a dot starts, visible in the shared pool). Dots' own background tasks and Duet are marked unmeasurable. An unknown pool reading still never dispatches (ADR 0003). The weekly review adds one question: did vendor agents drain the pool this week? Reserves stay at ChatGPT 20% and Claude 30%; they change only after a week of real data, not under the 48-hour rule.
3. **Private boundary.** Vendor apps' memories and connectors are outside our private scope ([data-boundary.md](../data-boundary.md)). Accounts used for private matters are not connected to dots or any other vendor agent.
4. **UI.** The vendors converged on one continuous thread, task cards, one-tap approvals and an activity view. That is already ADR 0012's first slice; no scope is added. Voice stays in the vendors' apps.
5. **Metrics.** The secondary share-of-use metric (ADR 0012, demoted by 0013) excludes vendor personal agents, as it already excludes Claude Code. New weekly **value test**: count tasks the platform completed that no single vendor could (cross-vendor review, switching vendors when one pool is low, private isolation). Zero for a whole month triggers a review of whether the platform is worth maintaining.
6. **Watch, not adopted:** Gemini agent (not offered in the owner's assumed region), Muse (no API), Claude Duet (US waitlist), "Sign in with Claude" for plugins (beta 2026-12-16; whether it allows third-party use of plan limits is unknown). Every subscription-login route follows ADR 0014's vendor-terms rule, with `auto_dispatch` per account as the kill switch.

7. **Open-source agents.** No change of base: OpenClaw stays. Hermes now passes the subscription-login gate of #62 for ChatGPT (officially listed); the February A/B plan stands, and the December small trial (#62 stage 2) is no longer blocked on login. Claude subscription login in Hermes exists only as community token reuse and is not used. We study zeroapi's `before_model_resolve` hook as a way to run our router per turn inside OpenClaw (research issue, no code yet). The ChatGPT setting that lets apps spend credits must stay off; the laptop configuration check verifies it.

## Consequences

- Less to build; the platform's value now rests on the value test, which makes it measurable for the portfolio.
- The shared ChatGPT pool can be drained by work we cannot see. The reserve and the unknown-means-stop rule are the guard; the real size of the effect needs laptop data.
- The owner's region (Taiwan) is an assumption, not verified. Region-based verdicts are rechecked when Gemini's agent expands.
- ADR 0014's open question on ChatGPT's per-app limit is answered: the per-app weekly cap exists (official help page).
- Unverified: whether OpenClaw's ChatGPT-login calls write to ChatGPT memory (the official page says plan sharing gives apps no access to ChatGPT memories, which suggests not; laptop check); dots availability and Plus quota size in Taiwan; Hermes 1.0 memory and usage features; scope of "Sign in with Claude"; Muse Windows pricing.

## Sources

- dots: https://openai.com/index/bringing-dots-to-more-people-in-chatgpt/ · https://techcrunch.com/2026/12/02/openai-rolls-out-dots-agent-to-chatgpt-plus/
- ChatGPT December updates (secondary): https://releasebot.io/updates/openai/chatgpt
- Claude Duet: https://9to5mac.com/2026/10/21/anthropic-takes-on-chatgpt-dots-and-meta-muse-with-claude-duet/
- Claude voice tasks: https://techcrunch.com/2026/12/17/claude-will-now-let-you-trigger-tasks-and-write-emails-by-voice/ · Claude December updates (secondary): https://releasebot.io/updates/anthropic/claude
- Claude shared memory: https://techcrunch.com/2026/08/25/claude-cowork-finally-remembers-what-you-told-the-app-in-chat/
- Gemini agent: https://9to5google.com/2026/12/14/gemini-app-agent/
- Meta Muse: https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/ · Windows app (secondary): https://letsdatascience.com/news/meta-releases-muse-ai-agent-as-native-windows-app-a3ecab6f
- Hermes 1.0 (secondary): https://magica.com/news/nous-research-hermes-agent-1-desktop-web-cloud · https://ai-tldr.dev/releases/nousresearch-hermes-agent-v1-0-0/
- ChatGPT plan in other apps (official): https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites
- Open-source survey (secondary): https://upsy.ai/guides/open-source-personal-ai-assistant · zeroapi: https://github.com/dorukardahan/zeroapi

## Update (2026-12-26)

- Mail and calendar entries on the owner's list (0026 point 6) do not break point 1: they show what waits for the owner. Booking, buying and calling stay out.
- **The monthly value test (point 5) and the weekly drain question (point 2) have no home**: nothing counts them. January 2027 is the first month that counts. Both are in #152.
