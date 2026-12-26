# 0013. Reliability before UI breadth; primary metric is on-time delivery with evidence

- Status: Accepted (2026-12-13). The Hermes Agent plan (preview and February A/B) was cancelled by [0017](0017-zero-based-2027-strategy.md); the metric still stands. The order was followed until 2026-12-25; then the owner asked for the phone panel, and it was built ahead of the remaining drills.
- Amends: [0012](0012-own-ui-and-north-star.md) (metric and first-slice order)

## Context

An outside review (Codex, 2026-12-13) and our own audit found that none of the Gate 0 acceptance issues had closed: there was no end-to-end record of a task handed over from the phone and delivered with evidence. The secretary also acknowledged a batch before writing and pushing the reply, so a crash in between lost the message. "Share of total AI use" is a lagging metric that dispatching more work can inflate, and it does not show whether work was finished.

## Decision

- Primary metric: of delegated tasks due in the period, the share delivered on time, with checkable evidence, without the owner having to chase. Retries count once; late, failed and undelivered stay in the denominator; owner cancellations are listed separately. Share of use (0012) becomes a secondary outcome metric.
- Order: task record (framework-neutral: id, goal, acceptance, next check, authorised scope, external receipts, evidence), secretary outbox (save result → push → ack only after the push service accepts), and failure drills (crash after send, crash after ack, model/vendor revoked, laptop off) come before UI breadth. The UI's first slice is the phone loop only: inbox, task card, approval card, notification that opens the same task. Layouts, palettes and other visual customisation follow.
- Plan: December is lean (specs, task record, outbox fix, drills, zero-quota Hermes Agent desk check); January is the main build together with the one-month cloud trial. The cloud host holds non-private data only unless the owner decides otherwise.
- Codex implements on the owner's laptop; Claude writes specs and reviews (cross-model review per 0005 still applies).
- Switching agent framework (e.g. Hermes Agent) needs evidence: a subscription-login and privacy-split gate first, then an isolated A/B against the OpenClaw baseline, not overlapping the cloud trial.

## Consequences

- Visual customisation in 0012 is delayed, not dropped; settings are still designed to be user-configurable.
- Every task needs acceptance criteria, which the secretary infers from the conversation where it can.

## Amendment (2026-12-13)

The owner approved splitting the Hermes Agent check (#62) into two stages. Stage 1 (12/14–16) is the zero-quota desk check above, plus which quota a subscription login bills. Stage 2 runs in December only if stage 1 shows no extra cost: one non-private MLAS request given in a single sentence from the phone, recording how many follow-ups the owner needed and the actual cost. If Hermes needs a paid API key, stage 2 is skipped. Stage 2 is a small usefulness probe, not the A/B; the formal comparison against OpenClaw stays in February and still does not overlap the cloud trial.

## Update (2026-12-26)

- Done from the list: the task record's core (`secretary work`), the outbox (#58), and one real delivery on 2026-12-22: tests run by our gate, accepted by the owner.
- **Not done: the metric itself.** The records it needs exist, but nothing adds them up (#152). One real delivery is not a rate.
- **Not done: the failure drills** (#16 in the private repo, stage 2 of the [phone hand-off](../acceptance/phone-handoff-e2e.md)).
- "Codex implements, Claude reviews" is no longer how we work. Either may write; 0005 says who reviews.
