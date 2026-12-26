# 0019. Position the project as a product, one user first

- Status: Accepted (2026-12-19; the owner asked to position the project as a product)
- Builds on: [0013](0013-reliability-first-and-delivery-metric.md) (metric), [0017](0017-zero-based-2027-strategy.md) (product and roadmap), [0018](0018-boss-layer-above-orca.md) (boss layer)

## Context

The repository read as a collection of tools and plans: a router, a ledger, a secretary, a doctor, and a long trail of decisions, some of them reversed. A reader, an interviewer or a future contributor could not tell in a minute what the project is for, who it serves, and whether it works. The owner asked whether presenting it as a product would be better.

## Decision

1. **Product goal, in the owner's words:** 「盡可能主動幫我正確完成我的事」: proactively get my things done, and done correctly, as far as possible. Every feature serves this goal; *proactively* and *correctly* are both required, so a proactive action without evidence of correctness does not count.
2. **We describe and plan the project as a product**, not as a toolkit. The README opens with the product page; components come after.
3. **Target user:** a person who pays for more than one AI subscription (for example ChatGPT Plus and Claude Pro) and hands real work to them. The first user is the owner.
4. **Problem:** each vendor's agent works inside its own walls. The person ends up choosing a model by hand for every task, runs out of the strong model's quota mid-week, cannot tell whether a "done" is actually done, and has no control over which memory a chat can see.
5. **Value proposition:** the owner's boss layer above the agents:
   - **Quota is not wasted.** Work goes to the account that has quota and fits the task; the strong model is paced so it lasts until reset.
   - **Delivery comes with evidence.** Tests decide whether work is done, not the worker's own report.
   - **Private stays private.** Private memory is kept apart from general chats; outward actions wait for the owner.
6. **Success metric:** the 0013 primary metric, the share of delegated tasks delivered on time, with checkable evidence, without the owner having to chase.
7. **Scope boundary:** one user first. Everything is built and verified for one person's setup. Multi-user features (accounts, sharing, hosting for others) are out of scope until the single-user product meets the 0017 value test; that would need its own ADR.

## Consequences

- Every new feature has to name which of the three values it serves and how the metric would show it.
- "Product" does not mean a public launch. A public release still needs the evidence 0017 asks for.
- Unverified: whether anyone other than the owner has this problem badly enough to want the product. No user research has been done.

## Update (2026-12-26)

- The owner's requirement: 「讓別人安裝好安裝檔和簡單帳號設定看客製化就要能用到完整功能」. Someone else must get every feature from an installer, a simple account setup and their own choices.
- This keeps point 7: one install serves one person, with that person's own subscriptions. We still host nothing for others. What changes is that "built for one person's setup" no longer allows anything tied to the first owner's laptop. The installer's design gets its own record.
