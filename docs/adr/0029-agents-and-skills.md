# 0029. Agents and skills: few, checked, and only where they earn their place

- Status: Accepted (2026-12-26; the owner asked for this strategy; the technical choices follow the owner's 48-hour rule and every one can be undone in settings)
- Builds on: [0002](0002-self-build-only-three-things.md) (reuse first), [0014](0014-vendor-native-first.md) (vendor-native agents), [0018](0018-boss-layer-above-orca.md) (Orca runs coding agents), [0020](0020-service-team-not-a-secretary.md) (roles are not agents)
- Continued by: [0030](0030-skills-that-learn.md) (skills the platform learns by itself)
- Amends: 0014 point 6: looking for skills no longer waits for phase 2, but only starts from a need we have seen
- Corrected 2026-12-31 after a GPT review: what the numbers hold for, what the gates do not see, and what is done by hand. No decision changed
- Proof: [docs/proofs/agents-and-skills.md](../proofs/agents-and-skills.md), checked by `tests/test_skill_strategy_design.py` and `scripts/e2e_skill_gates.py`

## Context

The platform can now add skills, plugins, MCP servers, hooks and subagents from many places, and OpenClaw writes skills of its own. The owner wants the agent to find and use ready-made skills by itself and to save tokens. What we found on 2026-12-26:

- **Good skills help, on the right work.** Curated skills raised pass rates by 16 points on average in SkillsBench, but by 4.5 in software engineering, and skills a model wrote for itself did not help (−1.3). In SWE-Skills-Bench 39 of 49 skills changed nothing, and three made results worse.
- **Our own trial says the same.** The well-known `obra/superpowers` set was tried on our work: with and without it all four runs passed the same 18 hidden checks, and with it they used about 40% more tokens. We borrow ideas from it (descriptions that begin with "use when", "done" only with fresh evidence) and do not install it.
- **More skills means the right one is missed more often.** The needed skill was loaded 73.5% of the time with no others around, 67.8% with 10 and 52.9% with 100.
- **Scanners do not make a public skill safe.** Trail of Bits got past ClawHub's, Cisco's and all three skills.sh scanners. In a study of 67,453 ClawHub skills, a quarter of those judged malicious had been flagged by no scanner.
- **More agents is not better by itself.** With equal reasoning tokens one agent matched or beat several. Subagents helped on work that splits into independent parts, and not on tightly coupled work such as coding.
- **The formats meet in one place only.** `SKILL.md` works in OpenClaw, Codex and Claude Code. Agent Plugins 1.0 (skills plus MCP) is read by Codex and OpenClaw; Claude Code keeps its own format. Hooks, commands and agents are not portable.
- **Tools, not skills, fill the prompt.** On the laptop's Claude path the skill list is 8.4k characters, the system prompt 40.3k and the tool list 98.7k.
- **OpenClaw's own gates have holes** (tested on 2026.12.10): see decision 4.

## Decision

1. **Put each thing in the cheapest place that can hold it.**

   | What it is | Where it goes |
   | --- | --- |
   | Must always hold (money, sending, privacy) | Code: permission, hook, plugin or test. Never only a skill |
   | A fact about the owner | Memory |
   | Knowledge about one repository | That repository's `AGENTS.md` or docs |
   | A procedure that comes back | A skill |
   | Reaching an outside service | A built-in tool; then a command-line tool plus a skill; an MCP server last, after the [12 checks](../agent-permissions.md) |

2. **A skill starts from a need, not from a catalogue.** The trigger is the same kind of work three times, or one failure that a procedure would have prevented. Then, in this order: what we have, what OpenClaw ships, a public one, our own. From a public skill we **take the idea and write our own text**. A copied file is the exception: official publisher, fixed version, every file read, no hidden or binary files.

3. **A skill stays only if it proves itself.** Four real tasks, each once with and once without it, judged by a check written beforehand. It stays when it passes at least three more than without. A skill that does nothing gets through one trial at most 9 times in 256 (about 3.5%). That holds only when the tasks and the check are fixed beforehand, all eight runs are made, each run is independent, and the same text gets one trial: with a second try it would be 6.9%. One trial a week at most, dispatched by the router like other platform work. A skill that is only meant to save tokens is declared so beforehand, and must pass all four tasks, as the runs without it do, and use at least 20% less on each. Which run goes first is drawn by a fair lot, for each task anew, and cached tokens count at a tenth; one that does nothing gets through at most 1 time in 16. When a skill leaves again: 0030.

4. **Four gates, because each one alone can be walked around.**

   | Gate | Stops | Does not stop |
   | --- | --- | --- |
   | `security.installPolicy` lets in only content that was recorded as read; the scan runs when it is recorded | An install or update whose content was not read | A file written straight into the folder |
   | Allowlist per agent | A new name in the folder | A file that takes an approved name; a learned skill |
   | Hash of every approved skill, compared by the doctor | Nothing; it notices a changed, extra or switched-off file, and anything in the learned-skills folder | A file that is gone again before the next look (every 5 minutes) |
   | Skill Workshop on `propose` | Lessons learned in the background taking effect unread | A skill the agent saves during a turn |

   The doctor looks in every folder OpenClaw reads for that agent (listed in the proof), the learned-skills folder too. Coding agents that run outside OpenClaw do not pass these gates; they should see only what is in the repository, which is reviewed. That holds as long as nothing is in the user-level skill folders (decision 6).

   **Recorded as read is not the same as worth keeping.** The gates ask whether somebody read exactly this text; a trial needs the skill installed, so the gates cannot ask for its result. The trial and the replay of 0030 are steps the team takes, and no program enforces them yet.

   The setup program (0033) sets the install policy, the hash check and `propose`. It sets no allowlist, so there a new name is noticed instead of prevented. There the doctor looks in the shared folder and in each agent's `skills`, `.agents/skills` and learned-skills folder. It does not look in what OpenClaw ships, in extra folders somebody configures later (unless they add them to `skill_dirs`), or in `~/.agents/skills`, because on somebody else's computer that folder belongs to other programs.

   A reading counts for every agent, and until that version is switched off. What OpenClaw ships is recorded as a whole, without a scan.

   Skills the platform learns are drafts and pass decision 3 like any other ([0030](0030-skills-that-learn.md)). Risk levels and who approves stay as in [skills/README.md](../../skills/README.md).

5. **At most 12 skills visible to one agent** (a setting). Skills for running OpenClaw itself belong to maintenance, not to the chief. Tools that the chief has not used for 30 days are switched off by the same list, because that is where the size is. First we measure what is really sent, since Codex and Claude Code may load tools late on their own.

6. **One source, handed to each runtime its own way.** The source is `skills/<name>/SKILL.md` with only the standard fields, plus hash and version in the registry.
   - OpenClaw gives the skills to the chief on every model. Its managed Claude turns load no Claude Code skills, so there is nothing to copy.
   - Coding agents in a repository read `.agents/skills` (Codex) and `.claude/skills` (Claude Code). When the first skill needs both, a script makes the copies and CI compares them. No symlinks, because of Windows.
   - **Nothing goes in `~/.agents/skills` on the laptop.** Codex may read that folder by itself, past OpenClaw's allowlist and past the private/general split.
   - Agent Plugins is the format if we ever publish. Until then we make no package.

7. **One agent by default.** A subagent is started for one of four reasons: a lot of reading of which only the conclusion is needed; independent parts that can run side by side; a review by another vendor; or keeping outside or private content away. At most four at once, one level deep. The roles of 0020 stay responsibilities, not agents. Coding agents stay with Orca and the vendors.

## Plan

| When | What | Who |
| --- | --- | --- |
| Now | This decision, its proof and checks | this change |
| Next | Install policy, hashes in the registry, the doctor's comparison, finding skills | the memory and skills work already under way |
| Then, on the laptop, with a backup | Workshop to `propose`, the allowlist, measuring the tools really sent | laptop |
| January | First trial of decision 3: one skill for work the owner really repeats | team |
| Every month | Switch off what is due by the rule in 0030; one line to the owner | chief |

`skills/team-mode` predates 0018 and is rewritten with #80; until then it stays off the allowlist.

## Stop rules

- Three trials in a row without a skill that stays: stop looking for skills and only write them after a failure.
- A skill file that nobody approved is moved out of the folder, which the doctor does by itself. The rest is done by the team, by hand: check that the agent no longer sees it, and find out where it came from. If the agent saved it itself during a turn, it becomes a draft and work goes on. If its origin is unknown or it comes back, no skill is used until that is explained. An allowlist or a disabled plugin is not enough: a learned skill passes both.
- A runtime ships signed, pinned skills with an audit we can read: use that and drop our own gate.

## Consequences

- Fewer skills than others show off. That is intended.
- The trial finds only large effects: a skill that lifts a task from 10% to 90% is kept 81% of the time, one from 40% to 60% only 11%. A small gain is not worth its place here.
- The gates stop mistakes and ordinary attacks. An agent that can write files as the owner can also change the registry; only separate accounts or a sandbox would prevent that.
- Unverified: what the laptop's Codex and Claude paths really send of the tool list; whether `~/.agents/skills` is read there (documented, not tested); how the vendors count cached tokens against the quota.

## Sources

Read on 2026-12-26 (partly as stored copies from September to December).

- SkillsBench: https://arxiv.org/html/2602.12670v1 · SWE-Skills-Bench: https://arxiv.org/html/2603.15401 · missed skills: https://arxiv.org/pdf/2610.18522
- Scanners: https://blog.trailofbits.com/2026/06/03/the-sorry-state-of-skill-distribution/ · https://arxiv.org/html/2606.01494
- Agents: https://arxiv.org/abs/2604.02460 · https://arxiv.org/pdf/2609.19759
- Formats: https://learn.chatgpt.com/docs/build-skills.md · https://code.claude.com/docs/en/skills.md · https://thenewstack.io/agent-plugins-open-standard/ · https://blakecrosley.com/blog/agent-plugins-standard
- OpenClaw: the docs inside the npm package `openclaw@2026.12.10` (`tools/skills`, `tools/skills-config`, `tools/skill-workshop`, `plugins/bundles`, `gateway/cli-backends`, `plugins/codex-harness-reference/auth`)
