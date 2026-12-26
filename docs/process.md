# How we work: PO and team

**Product Owner (PO): 草.** Decides *what* to build, in which order, and how much
money it may cost; accepts or rejects finished work.
**Team: the AI models** (lead, builders, reviewers; see `skills/team-mode/SKILL.md`).
Decides *how*: design, branching, tools, tests. Does not ask the PO technical questions.

## Flow

1. **Story.** A PO request becomes an issue from the *使用者故事* template: who / what /
   why plus acceptance criteria. Label `story`; priority P1–P3 from the PO.
2. **Product decisions only go to the PO** (label `po-decision`): scope, priority,
   spend, anything irreversible or outward-facing. One question, a recommended
   answer, and what each option costs.
3. **Build.** One branch and one PR per story (`Closes #n`). Tests for every
   acceptance criterion; docs list what is verified and what is not.
4. **Review.** A reviewer other than the author checks for correctness bugs; a
   different model family first, a second independent Claude for Claude's work when
   GPT's allowance is short (ADR 0005). Findings are fixed with a test each.
5. **CI** (lint, tests, secret scan, skill scan, personal-data scan) must be green.
   The team squash-merges under the PO's standing approval.
6. **Acceptance** (label `po-accept`). The PO checks the acceptance criteria against
   the running platform. Rejected → a follow-up story; accepted → issue closed.

## Labels

| Label | Meaning |
| --- | --- |
| `story` | A PO user story |
| `po-decision` | Waiting on a product decision from the PO |
| `po-accept` | Built and merged; waiting on PO acceptance |
| `needs-laptop` | Can only be verified on the owner's laptop (live accounts, quota) |
| `P1` / `P2` / `P3` | PO priority |

## What the PO never has to do

Pick libraries, resolve merge conflicts, read diffs, or run commands — unless a step
needs their own account, device or money, and then it comes as one clear step.
