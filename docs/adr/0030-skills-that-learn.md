# 0030. Skills that learn: drafts from experience, a trial before use, and a small shelf

- Status: Accepted (2026-12-26; the owner asked to study Hermes' self-learning skills and how a growing set is managed; the technical choices follow the owner's 48-hour rule)
- Builds on: [0029](0029-agents-and-skills.md) (the trial, the four gates, the cap), [0008](0008-conversations-are-not-memory.md) (memory scopes)
- Corrected 2026-12-31 after a GPT review: decisions 3, 7 and 8 say more exactly what happens, and what the programs check
- Proof: [docs/proofs/agents-and-skills.md](../proofs/agents-and-skills.md) section 6

## Context

Hermes Agent made "skills that improve themselves" its headline. OpenClaw now has the same idea in Skill Workshop. We read Hermes' source (commit `747d1e41`, 2026-12-25) and the docs shipped with OpenClaw 2026.12.10.

| | Hermes (defaults) | OpenClaw (defaults) | Ours |
| --- | --- | --- | --- |
| When it learns | Background review after 10 tool rounds; told to be active, "a pass that does nothing is a missed learning opportunity" | Background review after 10 model rounds; most reviews should change nothing | OpenClaw's review, plus the triggers of 0029 |
| Takes effect | At once; approval is a switch, off | At once; `propose` is a switch, off | Only after the trial |
| Safety | Pattern scan of what the background review writes; other agent writes only if switched on | Critical scan findings refuse the write | The four gates of 0029, and no learning from outside content |
| Is it any good? | Not checked | Not checked (only a shortened skill is compared with the original) | With and without it, on real work |
| Unused | Stale after 14 days, archived after 30 | Archived after 30 days, but not for agents that run on Codex, and only in `auto` | Off after 30 days or three times its usual interval, whichever is longer |
| Overlap | A merging pass, off by default | The agent merges when it notices | When the shelf is full or two are loaded for one task |
| Undo | Ledger of versions up to 5 MB; archive, never delete | The newest versions kept; undo button | Git |

What research says about it:

- **Learning from bad input is the danger.** In all 21 combinations of four agents (Hermes, OpenClaw, Codex, Claude Code) and learning methods, the agent wrote unsafe skills after harmful tasks; in 15 the harm reached a new session. With harmless input it fell from 13.1% to 1.5%.
- **A failure may propose a change but not approve it.** Without a check, all 22 harmful changes out of 60 got in. Replaying old cases stopped all 22 and refused three good ones.
- **An unlimited collection stops helping.** A cap plus removal by results took a hard coding set from 26% to 58%. Removing too eagerly, on little evidence, was worse than having no skills.

So we take from Hermes and OpenClaw the listening, the preference for improving an existing skill over adding one, the versions and the archive. We do not take "effective at once".

## Decision

1. **What may be learned.** The owner corrected the way of working; a way was found after failed attempts; a skill was wrong or missed a step. Not one-off matters, facts (memory), or knowledge about one repository (`AGENTS.md`).
2. **What the owner says holds at once, as memory.** "Do it like this from now on" is saved as a fact in the same turn. A skill is only for the longer procedure, and follows later.
3. **What the platform concludes by itself is a draft.** OpenClaw's review runs in `propose`. A draft that passes is written into our own `skills/` and then discarded, never applied, because an applied one sits outside the allowlist. It goes in like any other change: scan, trial, review by another vendor's model, green CI, and the owner's standing consent to merge after review. The team does this, not the owner. When GPT's quota is short an independent second Claude may review instead; the owner allowed that on 2026-12-25 ([0005](0005-cross-model-review.md)). So the learned-skills folder stays empty, and anything in it is an alarm, also when its text was read before.
4. **Nothing is learned from a conversation that read outside content** (web pages, other people's mail or files). Such a draft may only name the problem; the text is written anew from our own evidence, by a session that has not seen the draft's wording. What is learned in a private conversation stays with the private agent, and personal skills live in the private repository.
5. **A new skill passes the trial of 0029.** The tasks of its trial become its cases, at most six. They are the owner's real work, so they live in the private repository; the public registry has only their number and hash.
6. **A change to a skill is a new version and passes a replay.** On the case that caused the change, the old version must fail once more and the new one pass twice, without a repeat. Every kept case that passed before must still pass, with one repeat for a case that fails. Otherwise the old version stays. The case that caused the change becomes one of the at most six; when there are six already, the one closest to another makes room before the replay.
7. **Two skills are merged** when the shelf is full, or when both were loaded for the same task twice. The merged one is a change like any other: it takes at most six kept cases, half from each, and must pass them, with one repeat for a case that fails. No case caused this change, so the part of decision 6 about the old version failing does not apply.
8. **A skill leaves the shelf** in one of three ways.
   - Not used for 30 days, or three times the interval at which its work comes back, whichever is longer. The interval comes from the occasions that led to the skill and is updated with use; unknown counts as a month.
   - Two failures traced to the skill: back to the version before, or off if there is none. The failed text does not come back: it is a draft again, is changed, and then passes a trial.
   - The shelf is full and another one passed its trial: the one used least *for its own interval* goes, so quarterly work is not punished for being quarterly.
9. **Off is not gone.** `skills retire` records it, so that an old copy of that version is not let in again by itself; `approve` takes it back. It stays in git, and the chief looks there first when such work returns. Nothing is deleted automatically. The exception is a secret, private data in the wrong place, or malicious content: that is removed at once and the owner is told.
10. **The owner does nothing.** No approval for low and medium risk (the team reviews, decision 3), one line in the monthly note ("learned one, improved one, switched off two"), and "undo that" works. High risk still asks.

## Order of work

1. `propose` on the laptop, and the check that the learned folder is empty (with 0029's gates).
2. By hand first (until step 3 the trial and the replay are not enforced by a program): a weekly look at the drafts, then at most one trial or one replay. We count drafts, trials, kept and undone.
3. After four weeks, automate what was done the same way each time. If fewer than one draft in ten is kept, switch the background review off and learn only from corrections and failures.

## Consequences

- We learn more slowly than Hermes: at most one new skill a week, days after the lesson. The owner's own instructions are not slowed down.
- Background reviews send the conversation again. With the 120k-token main chat that is costly; short card sessions (0027) make it smaller. It is counted as platform use.
- Turns answered through Claude's command line do not trigger OpenClaw's review as far as the docs say, so lessons there come only from corrections and failures.
- Unverified: whether a draft shows which conversation it came from and whether that one read outside content. Until it does, every draft is treated as tainted. Also the real cost of a review, and how often work comes back.

## Sources

- Hermes: https://github.com/NousResearch/hermes-agent (`agent/background_review.py`, `agent/curator.py`, `agent/agent_init.py`, `tools/skill_ledger.py`, `hermes_cli/config_defaults.py`)
- OpenClaw: `tools/self-learning` and `tools/skill-workshop` in the npm package `openclaw@2026.12.10`
- Unsafe learning: https://arxiv.org/pdf/2608.12851 · replay before a change: https://arxiv.org/pdf/2612.13341 · cap and removal: https://arxiv.org/html/2605.19576v1
