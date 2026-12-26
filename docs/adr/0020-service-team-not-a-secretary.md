# 0020. A service team for the owner, not a secretary

- Status: Accepted (2026-12-19; the owner asked to replace the secretary concept, then approved merging the ADR and its implementation in PRs #93, #95 and #100–#102; reviewed across vendors, see Review)
- Builds on: [0013](0013-reliability-first-and-delivery-metric.md) (delivery metric), [0014](0014-vendor-native-first.md) (vendor-native first)
- Related: [0017](0017-zero-based-2027-strategy.md) (strategy), [0018](0018-boss-layer-above-orca.md) (boss layer above Orca), [0019](0019-position-as-a-product.md) (product goal), [0026](0026-the-list-is-changed-from-the-phone.md) (the list takes the place of reports)

## Context

The owner said the "secretary" (祕書) feels wrong and asked for "a professional team that serves the boss", naming butler, steward and maid as examples, then added that the names were only examples.

The team agrees the word is wrong, for three reasons beyond taste:

1. **It undersells the job.** A secretary reminds and schedules. The product goal (ADR 0019) is 「盡可能主動幫我正確完成我的事」: notice what needs doing, get it done by the right worker within quota, prove it is correct, and report. A reminder is the weakest form of that.
2. **It hides who is responsible.** The boss layer already has separate duties: quota, evidence, privacy, repair, and the vendor agents that do the work. Calling all of it "the secretary" makes it impossible to say which part refused, approved or is waiting.
3. **It invites the wrong failure.** One persona that "does everything" is the setup in which a model promises things on its own say-so. Orca's docs (ADR 0018) show that rules written only as instructions to a model are not enforced.

## Decision

1. **The owner deals with one head of staff.** Chat and phone have one voice. The other roles are not separate chat partners, but the owner can ask through the same voice to see any role's view: "show me the evidence", "why did GPT get this", "what did maintenance change yesterday".

2. **The head of staff owns outcomes, not reminders.** It is accountable for each job the owner hands over or commits to: it tracks deadlines and open decisions, notices stalled work, replans when a worker fails or quota changes, prepares everything it is allowed to before asking, and follows up until the job is verified and delivered. The ladder it climbs is reminder → briefing ("due tomorrow, two inputs missing") → prepared work ("I drafted it; one assumption needs your call"). Accountable for completion, it still cannot certify completion itself.

3. **Six stable responsibilities, each with a stable id.** A responsibility is a duty with a hard limit. Components fulfil it today and can be replaced without the owner's picture changing. None of them is a new agent.

   | Id | Default name | Duty | Fulfilled today by | Hard limit, enforced in code |
   | --- | --- | --- | --- | --- |
   | `chief_of_staff` | 總管 | Outcomes, follow-up, reports, the owner's standing instructions and preferences | OpenClaw main agent; `secretary` (briefs, check-ins, commitments, standing orders) | Cannot approve its own outward actions, spend, or certify "done" |
   | `resources` | 資源 | Quota, money, pacing, provider availability, attribution | `router/` policy, ledger, usage, attribution, lane | Unknown quota does not dispatch (0003, 0010); paid lane only by the owner (0009) |
   | `specialists` | 專員 | Do the work, by capability (engineer, researcher, writer…), not by vendor | OpenClaw sub-agents, Codex, Claude Code, Orca workers | Never mark their own work verified or change their own acceptance criteria |
   | `verification` | 驗收 | Decides "verified" from evidence agreed before the work starts | `router/outcomes.py`, `evals/`, verified delivery (#59) | A worker's "succeeded" is not evidence |
   | `permissions` | 權限 | Memory scopes; outward actions; policy checks | `scopes/`, pre-approval rules in `orders`, `router/legality.py` | Three separate checks: approving a send does not open private memory, and opening private memory does not approve a send |
   | `operations` | 維運 | Keeps the platform running | `doctor/` | Repairs only what is recoverable; never weakens quota, permission or verification checks to restore service |

   The watch-and-brief loop called "the secretary" today is the head of staff's eyes and diary. Its behaviour does not change in this decision.

4. **Owner agreement includes standing authority.** Four levels: observe, prepare, act within standing authority, ask each time; plus prohibited. A pre-approval rule the owner wrote counts as agreement within its scope; it is revocable, logged, and checked again right before the action. Anything outside a rule waits for the owner.

5. **Work has four states:** executed (a specialist finished), verified (evidence passed), delivered (the owner has it), accepted (the owner said it is right). Only verification moves work to verified; only the owner moves it to accepted. Details land with #59.

6. **Reports explain from recorded events, not from a story.** Default wording is plain: "GPT took this because Claude reached your 70% limit." Role names may phrase it, but every explanation must come from a routing, ledger or test record. Reports keep the 8-line limit and can be expanded to the evidence.

7. **Customization has four layers, and only the first is cosmetic.**
   - Identity: role names, how the owner is addressed, language, theme.
   - Communication: formality, length, report times, when to interrupt.
   - Initiative: how far to go before asking (remind, brief, prepare).
   - Delegation: standing authority, budgets, preferred providers, evidence required, specialist profiles.

   Themes change identity only. Switching themes never changes permissions, budgets, routing or evidence. Shipped themes: the neutral default above; a manor theme (執事, 管家, 女僕, 侍從長, 門房, 工匠); an office theme (幕僚長, 財務, 專員, 品管, 權限, 資訊). The owner can write their own.

8. **Operational identifiers do not change.** The package `ai_workbench.secretary`, the `secretary` command, `secretary.toml` and the scheduled job names stay. Only text the owner reads changes. If OpenClaw ever shows a display label separate from the job name, the label may follow the theme; the job name still does not.

9. **Build order follows the goal, not the names.** Separate pull requests, test first:
   1. **Prepared work:** before a deadline, the head of staff gathers inputs and drafts what it is allowed to, then asks the owner one decision. Starts with commitments the secretary already tracks; draft only, no outward action.
   2. **Verification gate:** work is not reported "done" until evidence passes (#59); the four work states above.
   3. **Persona and themes, last:** a `[persona]` config section read by push titles, brief titles and the standing-order identity. Its tests: a config without `[persona]` renders as today; an invalid persona falls back to defaults; a custom name cannot inject instructions into standing orders; a theme switch leaves routing, approvals and scopes byte-identical; reinstalling leaves exactly one job per schedule.

   Names are configuration and change nothing the owner gets done, so they wait. Steps 1 and 3 touch the standing orders, which are on the AGENTS.md "confirm before change" list, so those pull requests show the rendered text before and after.

## Consequences

- One picture for the whole boss layer. Each ADR 0019 value has a responsible role (quota → resources, evidence → verification, privacy → permissions), and the phone panel's tabs are simply the team's desks.
- The bar rises: the metaphor only holds if the head of staff actually prepares and finishes work. Renaming without step 2 would be cosmetic.
- Risk: role names tempt building six agents. They are labels on responsibilities; a new agent needs its own decision.
- Unverified: whether the owner feels served. After two weeks of use, compare with the secretary period on the 0013 metric, owner follow-ups needed, useful work started before the owner asked, unnecessary interruptions, and wrong "done" claims (target zero); and ask the owner one question: "Does it feel like a team takes care of your work, or like you manage AI tools yourself?"

## Feasibility proof

The owner's standing rule (2026-12-19): imagine the scenario, then prove the design feasible before building. [docs/proofs/service-team.md](../proofs/service-team.md) does this for the first real task, a job search with the existing `tw-job-scout` skill, and `tests/test_service_team_design.py` checks it by machine:

- **Quota:** the platform's share of an account stays at or below `stop - reserve + k*c_max` whatever the owner does (Claude 40%, ChatGPT 50%, plus one task). This is checked with the real router limits. The owner always keeps the rest. If work does not fit, it is postponed, never overspent. Per-task costs are unverified until the first week's ledger readings.
- **Invariants I1-I4** (outward actions approved, done only by independent evidence, private stays private, only the owner accepts) hold by induction. An exhaustive search of the role state machine finds no violation, and removing any one of the seven guards produces a counterexample. The proof assumes specialists hold no outward credentials (A1), which needs a laptop check.
- **Interruptions:** at most `2 + D + C` per day (default 7; quiet hours at most C), no decision is dropped, and decisions prepared one brief-gap ahead of their deadline need no interruption at all.

## Review

- Cross-vendor review (ADR 0005): GPT (`gpt-6.3-astra`, Codex CLI 0.174.0, read-only), 2026-12-19, verdict *accept with changes*. Adopted: responsibilities separate from components with stable ids (3); outcome ownership and initiative (2); separate enforcement inside permissions (3); standing authority counts as agreement (4); four work states (5); explanations from records (6); four customization layers, themes cosmetic only (7); job names kept, fixing a contradiction in the first draft (8); regression tests (9); broader success measures (Consequences).
- Not adopted: relaxing "unknown quota does not dispatch" per resource class. That rule belongs to ADR 0003 and 0010 and is out of scope here; a change would need its own decision with data.
- Changed from the review's suggestion: neutral default names are short Chinese job titles (資源, 專員, 權限, 維運) rather than English titles, because the owner reads Chinese; English ids stay in config.

## Update (2026-12-26)

- All three build steps are merged. Prepared work runs on the laptop since 2026-12-22, through an agent that has only web search and page reading.
- **When the reports stop (0026), two promises here lose their carrier:** ordinary items wait for "the next brief" instead of a push, and prepared decisions are shown there. Both must appear under "waiting for you" in the panel first, and the interruption bound must be stated again without briefs.
- The question "does it feel like a team takes care of your work?" is due on 2027-01-05, two weeks after prepared work was switched on.
