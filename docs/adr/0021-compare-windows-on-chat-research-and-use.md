# 0021. Compare windows on chat, research and real use, not only on finished issues

- Status: Accepted (2026-12-22; the owner approved merging and said to adjust the thresholds as real cases come up; from GPT's two reviews of the repository)
- Amends: [0017](0017-zero-based-2027-strategy.md) (Hermes revisit), [0018](0018-boss-layer-above-orca.md) (Orca bot side-by-side trial)
- Details: [chat and research quality items](../acceptance/chat-and-research-quality.md)

## Context

GPT reviewed the repository on 2026-12-20. It found the delivery side clear: who takes the work, when it counts as done, and how to interrupt the owner less. It found the other two jobs the owner listed for the one window (ADR 0001, `reference.md` goal: chat, research, new and old projects) weakly checked. Nothing measures whether the owner still likes the head of staff's personality after months, or whether research misses evidence that would change the conclusion.

Every window comparison we planned counts engineering results: the Orca bot trial (ADR 0018) compares finished work, follow-ups and interruptions; the Hermes revisit (ADR 0017) waits for an OpenClaw limit. A window can win those counts and still be the one the owner does not want to open.

## Decision

1. **Chat and research get acceptance items** (C1–C5, R1–R4 in the details page). The two new ones are long-term personality fit and *decisive-evidence recall*: research questions seeded with a source that overturns the obvious answer. **The owner is not asked to score every chat**; scoring changes the experience being measured. Chat signals come from the logs (corrections, voluntary chats per week, 4-week trends), plus one monthly question.
2. **The owner's effort is a cost** in every comparison: minutes spent explaining, data moved by hand, follow-ups, corrections, and whether the result was used. These come from task and chat logs, not from forms.
3. **Every window comparison uses three groups of measures**, and a challenger replaces the current window only if all three hold:
   - engineering counts as in ADR 0018 are not worse, with owner effort counted as above;
   - chat signals (C2) are not worse and research misses (R1, R2) are not higher;
   - **the owner wants to open it**: only voluntary opens count. Opens within 15 minutes of that window's notification are neutral, and opens that start by asking for progress count as cost, because a window that makes the owner chase it gets opened more for the wrong reason.
   Then **the owner decides which window stays**. The counts inform that choice; they do not overrule it.
4. This applies to the Orca bot week (ADR 0018 §5), a Hermes revisit (ADR 0017 §5), the phone panel (planned for April to June, running since December), and any vendor app treated as a peer (ADR 0016).
5. **Hermes gets one cheap side-by-side question in January** (the owner chose this on 2026-12-20, amending ADR 0017 §5, which deferred Hermes until OpenClaw hit a limit). After the first real delivery (#106 stage 1): install Hermes on the laptop, check first that it signs in with an existing subscription and costs nothing extra (stop otherwise, #62), then run one non-private question the owner needs anyway in both windows with the same model and data access, recording any difference in conditions. The owner only says which answer is more worth using. Whether to go further is decided after that.
6. **Small samples are reported as bounds**, not as rates: ten passes out of ten only show a failure rate below about 26% at 95% confidence (`ai_workbench.evals.bounds`).

## Consequences

- The owner does almost nothing extra: one monthly question and the final choice. The team writes the log readers.
- A trial week cannot prove research quality on its own; R1 needs 10 seeded questions per window, run by the team, not the owner.
- Unverified: whether each window's logs show open time, the preceding notification and the first message (OpenClaw yes in principle; Orca and vendor apps unknown). Where a window has no such log, its opens are recorded as unknown, not guessed. The 15-minute window and the progress-question patterns are defaults to calibrate on real logs.
- Cross-vendor review (ADR 0005): the decision answers GPT's two reviews of 2026-12-20; the final text was not reviewed again.

## Update (2026-12-26)

- **Point 5 is done.** One question, same GPT model, both windows (2026-12-23). The owner left the pick to the team on 12-25: Hermes' answer was slightly better, and took twice as long (215 s against 105 s). One question run through Hermes' Codex mode does not show its memory or tools, and none of the three groups in point 3 was measured. So OpenClaw stays and there are no further Hermes tests until 0017 point 5 applies.
- Point 3 was not applied to the phone panel: the owner asked for it, so there was no comparison to win. The voluntary-open count still applies to it.
- **Nothing counts weekly chats and corrections yet**, so the four-week trend (C2) has no input. Without it the first comparison cannot be made before February.
