# 0031. One agent for the owner, whichever vendor answers

- Status: Accepted (2026-12-26). Writes down the owner's principle of 2026-12-23, 「對我來說只該視為一個智能體 不管背後是什麼」 (to me it should count as one agent, whatever is behind it), and what has run on the laptop since then.
- Builds on: [0003](0003-unknown-quota-never-dispatches.md), [0017](0017-zero-based-2027-strategy.md) point 3 (the owner's chat never stops because the router fails), [0020](0020-service-team-not-a-secretary.md) (one voice)

## Context

On 2026-12-23 the main chat failed because ChatGPT's 5-hour window was full. Claude had allowance left. The owner had done nothing wrong and should not have to know which window was empty. The rule that followed was applied on the laptop and existed only in notes.

## Decision

1. **A vendor that is down, signed out or used up is not a failed chat.** While another subscription in the settings can answer, the owner gets an answer. The paid lane is never used for this (0009). If none can, the owner is told so in plain words, with the time the first one is expected back.
2. **Order for the owner's general chat:** the model the owner picked in that conversation; otherwise the one the per-turn router picks from fresh readings; otherwise the configured default. Behind each stands a fallback at another vendor.
3. **This holds for the owner's own turns only.** Background work never moves to another vendor on its own: it asks the router, and unknown quota still means wait (0003).
4. **What the vendors must share is ours:** the conversation, the cards (0027) and the facts (0028), so a change of vendor does not lose the thread.

## Consequences

- When ChatGPT is used up, the owner's chat uses Claude's scarcer week. The reserve in 0010 limits the platform, not the owner, so it does not stop this.
- Exceptions today:
  - **A model picked by hand** in the app may switch the fallback off for that conversation. The panel should say so or put it back.
  - **The private chat has no fallback.** Both vendors are allowed there (0007), but the owner has not been asked whether a private conversation may continue at the other one.
  - **The cloud trial host** has ChatGPT only (0023), so it can fail this way for its month.
  - **The three report jobs** also fall back to Claude without asking the router, against point 3 (#153). It is small, and it ends when the reports do (0026).
- Verified: the fallback answered in a separate test conversation, and later in the main chat when ChatGPT reached its limit. Not verified: Claude running out while ChatGPT has allowance, and both running out (the message point 1 asks for in that case is not built).
