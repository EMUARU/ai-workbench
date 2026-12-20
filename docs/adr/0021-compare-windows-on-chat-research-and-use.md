# 0021. Compare windows on chat, research and real use, not only on finished issues

- Status: Proposed (2026-12-20; from GPT's review of the repository; the thresholds are defaults for the owner to accept or change)
- Amends: [0017](0017-zero-based-2027-strategy.md) (Hermes revisit), [0018](0018-boss-layer-above-orca.md) (Orca bot side-by-side trial)
- Details: [chat and research quality items](../acceptance/chat-and-research-quality.md)

## Context

GPT reviewed the repository on 2026-12-20. It found the delivery side clear: who takes the work, when it counts as done, and how to interrupt the owner less. It found the other two jobs the owner listed for the one window (ADR 0001, `reference.md` goal: chat, research, new and old projects) weakly checked. Nothing measures whether the owner still likes the head of staff's personality after months, or whether research misses evidence that would change the conclusion.

Every window comparison we planned counts engineering results: the Orca bot trial (ADR 0018) compares finished work, follow-ups and interruptions; the Hermes revisit (ADR 0017) waits for an OpenClaw limit. A window can win those counts and still be the one the owner does not want to open.

## Decision

1. **Chat and research get acceptance items** (C1–C5, R1–R4 in the details page). The two new ones are long-term personality fit (4-week rolling scores, alert on a 0.5 drop) and *decisive-evidence recall*: research questions seeded with a source that overturns the obvious answer.
2. **Every window comparison uses three groups of measures**, and a challenger replaces the current window only if all three hold:
   - engineering counts as in ADR 0018 are not worse;
   - chat scores (C2) are not lower by more than 0.3, and research misses (R1, R2) are not higher;
   - **the owner actually opens it**: in the second half of the trial the owner opened the challenger voluntarily at least as often as the current window, counted from the phone's own screen-time numbers (Android Digital Wellbeing) and window logs, then the owner answers one question: "which one do you want to keep opening?"
3. **The owner's answer decides** when the counts are close. Revealed use beats stated preference when they disagree, and the disagreement is recorded.
4. This applies to the Orca bot week (ADR 0018 §5), a Hermes revisit (ADR 0017 §5), the phone panel (April to June), and any vendor app treated as a peer (ADR 0016).
5. **Small samples are reported as bounds**, not as rates: ten passes out of ten only show a failure rate below about 26% at 95% confidence (`ai_workbench.evals.bounds`).

## Consequences

- The owner does a little more: three taps after a chat (already planned in Gate 0), one monthly question, one weekly screen-time look during a trial.
- A trial week cannot prove research quality on its own; R1 needs 10 seeded questions per window, run by the team, not the owner.
- Unverified: whether Digital Wellbeing separates the OpenClaw web window from other browser use (it counts apps, so a browser tab may need a home-screen web app to be counted separately).
- Cross-vendor review (ADR 0005) pending.
