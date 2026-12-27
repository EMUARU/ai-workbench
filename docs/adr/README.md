# Architecture decision records

Short records of decisions that shaped this project: the context, what was decided, and what it costs. A new decision gets the next number; a reversed decision is marked **Superseded** and links to its replacement, never deleted.

## Start here

The current direction is in five records. Read them first; the rest explain how we got there.

- [0019](0019-position-as-a-product.md): who the product is for, the problem, the value, one user first.
- [0017](0017-zero-based-2027-strategy.md): what the product is in 2027, the roadmap, and the stop rules.
- [0018](0018-boss-layer-above-orca.md): we are the boss layer above Orca and OpenClaw, not a rebuild of them.
- [0013](0013-reliability-first-and-delivery-metric.md): the primary metric, on-time delivery with evidence.
- [0025](0025-chat-inside-the-phone-panel.md): why the owner's window is now our phone panel, with [0027](0027-one-stream-per-space-short-sessions-behind.md) for how it is organised.

All records were checked against what is built and running on 2026-12-26: [what changed, what waits, and why](../meetings/2026-12-26-adr-review.md).

## All records

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-openclaw-as-the-window.md) | Use OpenClaw as the single chat window | Accepted (OpenClaw is the engine; the window is also our panel, 0025) |
| [0002](0002-self-build-only-three-things.md) | Self-build only three things; built-ins must pass a real test first | Accepted (refined by 0014, 0018, 0025, 0028; the count of three is history) |
| [0003](0003-unknown-quota-never-dispatches.md) | Unknown quota never means "go" | Accepted (narrowed by 0010; extended by 0022) |
| [0004](0004-public-code-private-data.md) | Public code repo, private data repo | Accepted (memory backup: 0031, not on the laptop yet) |
| [0005](0005-cross-model-review.md) | Every change is reviewed by a different model | Accepted (a second Claude may review when GPT is short) |
| [0006](0006-ntfy-for-phone-push.md) | Replace OpenClaw web push with ntfy | Accepted |
| [0007](0007-cloud-models-for-private.md) | Private chats use cloud subscription models, not local models | Accepted |
| [0008](0008-conversations-are-not-memory.md) | Conversations are not memory; memory has scopes | Accepted (30-day deletion of private transcripts not done) |
| [0009](0009-owner-controlled-paid-lane.md) | Paid fallback lane is an owner-only switch with a monthly cap | Accepted |
| [0010](0010-pace-strong-quota.md) | Pace the strong model's quota, keep a reserve for the owner | Accepted (not yet checked in real use) |
| [0011](0011-vendors-as-config.md) | Vendors are configuration; subscriptions and APIs are separate | Accepted |
| [0012](0012-own-ui-and-north-star.md) | Own UI over the gateway; one north-star metric | **Superseded** by 0013 (metric) and 0017 (UI scope); parts returned in 0025 and 0027 |
| [0013](0013-reliability-first-and-delivery-metric.md) | Reliability before UI breadth; on-time delivery with evidence is the primary metric | Accepted (Hermes plan cancelled by 0017; the metric is not measured yet) |
| [0014](0014-vendor-native-first.md) | Use vendor-native agent features first; self-build only the cross-vendor layer | Accepted (refined by 0016, 0018, 0029) |
| [0015](0015-digital-agency-guide-as-process-baseline.md) | Japan Digital Agency's AI-driven development guidebook is the process baseline | Accepted |
| [0016](0016-vendor-personal-agents-are-peers.md) | Vendor personal agents are peers; we are the cross-vendor control plane | Accepted (amended by 0017, 0025) |
| [0017](0017-zero-based-2027-strategy.md) | Zero-based 2027 strategy: evidence-backed work across vendors within subscription limits | Accepted (amended by 0021, 0024, 0025, 0027; calendar updated 2026-12-26) |
| [0018](0018-boss-layer-above-orca.md) | Be the owner's boss layer above Orca, not a rebuild of it | Accepted (Orca trial deferred to February) |
| [0019](0019-position-as-a-product.md) | Position the project as a product, one user first | Accepted |
| [0020](0020-service-team-not-a-secretary.md) | A service team for the owner (one head of staff who owns outcomes, six responsibilities, themes are cosmetic), not a secretary | Accepted |
| [0021](0021-compare-windows-on-chat-research-and-use.md) | Compare windows on chat quality, research quality and which window the owner actually opens, not only finished issues | Accepted (Hermes question done: not adopted) |
| [0022](0022-measure-readability-and-advise.md) | Measure how often each vendor's quota can be read; with two unreliable vendors the router only advises | Accepted |
| [0023](0023-cloud-trial-is-a-second-window.md) | The January cloud trial is a second, separate window: no sync, no way back to the laptop, non-private by absence, disposable host | Accepted (merged; the host does not exist yet) |
| [0024](0024-phone-panel-looks-first.md) | The phone panel comes early, and its first version only looks | Accepted (amended by 0025, 0026) |
| [0025](0025-chat-inside-the-phone-panel.md) | The owner chats inside the phone panel | Accepted; amends 0017 and 0024 (amended by 0027) |
| [0026](0026-the-list-is-changed-from-the-phone.md) | The owner's list is changed from the phone, and takes the place of reports | Accepted; amends 0024 |
| [0027](0027-one-stream-per-space-short-sessions-behind.md) | One continuous chat per space for the owner, a short session per card behind it | Accepted |
| [0028](0028-one-line-per-fact.md) | Memory is one line per fact, and a turn gets only the few that fit | Accepted; amends 0002 for memory |
| [0029](0029-agents-and-skills.md) | Agents and skills: few, checked, and only where they earn their place | Accepted; amends 0014 |
| [0030](0030-skills-that-learn.md) | Skills that learn: drafts from experience, a trial before use, and a small shelf | Accepted |
| [0031](0031-memory-backup-is-sealed.md) | The memory backup is sealed on the owner's computer, with the owner's own key | Accepted |
| [0032](0032-one-agent-whoever-answers.md) | One agent for the owner, whichever vendor answers: a used-up vendor is not a failed chat | Accepted |
| [0033](0033-anyone-can-install-it.md) | Anyone can install it: one installer, one page of questions, the full feature set | Accepted; amends 0017 and 0019 |
| [0034](0034-the-private-chat-is-a-page-of-its-own.md) | The private chat is a page of its own, behind a PIN or a fingerprint | Accepted |
| [0035](0035-prove-it-against-the-market.md) | "Better than every product" is a claim we test: a scoreboard that may only err against us, and whose losses are the backlog | Accepted |
| [0036](0036-ask-unless-the-button-was-allowed.md) | Operating the screen: ask unless the owner allowed that very button, whatever its language | Proposed |

## Plans that were dropped

| Plan | Where it was | Replaced by |
| --- | --- | --- |
| Full custom chat UI (PWA, three layouts, six palettes) | 0012 | A small phone panel (0017), which has since taken in chat (0025), spaces and cards (0027) one step at a time |
| "Share of total AI use" as the north-star metric | 0012 | On-time delivery with evidence (0013) |
| Private chats on a local model only | first router rule | Cloud subscription models (0007); the old rule is an off-by-default option |
| Hermes Agent preview and February A/B against OpenClaw | 0013 | One question side by side on 2026-12-23 (0021): not adopted; looked at again only when OpenClaw hits a concrete limit (0017) |
| Morning, evening and weekly reports in the chat | `docs/secretary.md` | The owner's list, changed from the phone (0026); the reports still run until their contents have moved |
| Waiting until 2027 for the router per turn and the phone panel | 0017 | Both running in December 2026 |
| Our own coding team (worker handling, worktrees) | `skills/team-mode/` | Orca runs coding agents; team mode narrows to glue after a laptop trial (0018) |
| Week-by-week build plan of December 2026 | `docs/architecture.md` | Roadmap in 0017; the old plan is in [docs/archive](../archive/) |
