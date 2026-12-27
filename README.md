# ai-workbench

[繁體中文](README.zh-TW.md)

> **Goal:** proactively get my things done, and done correctly, as far as possible. (盡可能主動幫我正確完成我的事, the owner's own words)

**The owner's boss layer above AI agents.** For a person who pays for more than one AI subscription, ai-workbench decides which agent gets each task, keeps the strong model's quota from running out, accepts work only with evidence, and keeps private memory out of general chats.

## The product in one page

**Who it is for.** A person who pays for several AI subscriptions (for example ChatGPT Plus and Claude Pro) and hands real work to them. The first and only user so far is the owner of this repository.

**The problem.** Each vendor's agent works inside its own walls. So the person picks a model by hand for every task, runs out of the strong model's quota mid-week, cannot tell whether a "done" is really done, and has no say in which memory a chat can see.

**What it does.** Three promises that serve the goal:

| Promise | How |
| --- | --- |
| Quota is not wasted | Each task goes to an account that has quota and fits the task. Unknown quota never dispatches. The strong model is paced to last until reset, with a reserve for the owner. |
| Delivery comes with evidence | Tests decide whether work is done, not the worker's own report. A second vendor reviews; outward actions (send, merge, push) wait for the owner. |
| Private stays private | Private and general chats are separate agents with separate memory; an audit checks the leak paths. |

**How success is measured.** The share of delegated tasks delivered on time, with checkable evidence, without the owner having to chase ([ADR 0013](docs/adr/0013-reliability-first-and-delivery-metric.md)).

**Scope.** One user first. Multi-user features wait until the single-user product proves its value ([ADR 0019](docs/adr/0019-position-as-a-product.md)).

## Architecture

```
 Entry       phone ─┐ Tailscale (no public endpoint)
             laptop ┴─► own small phone panel: chat, tasks, quota
                        OpenClaw web UI on the computer (same conversation)
                                 │
 Boss layer  this repo: router · quota ledger · delivery evidence · private/general split
 (ours)                 secretary · self-healing doctor
                                 │
 Execution   OpenClaw (runtime, memory, subagents)     Claude Code, Codex (Orca: trial in Feb)
                                 │
 Models      subscriptions: ChatGPT Plus (incl. Codex) · Claude Pro · Muse (manual)
             paid lane: off by default, owner switch, monthly cap
```

We build only the boss layer. The runtime and the coding workspace are existing open-source products; we do not rebuild them ([ADR 0018](docs/adr/0018-boss-layer-above-orca.md)). Everything runs on the owner's laptop today; a one-month cloud trial for non-private work starts in January 2027. Details: [architecture](docs/architecture.md).

## Install your own

It runs on your own computer with your own ChatGPT or Claude subscription. From v0.6.0 on, the [download page](https://github.com/EMUARU/ai-workbench/releases/latest) has the installers. The setup page is in Traditional Chinese for now.

- **Windows**: run `AI-Workbench.exe`; no administrator rights. It is not signed, so Windows warns about an unknown publisher: choose "More info", then "Run anyway".
- **Linux** (Python 3.12+): download `install.sh` and run `sh install.sh`. On a server without a screen it tells you how to reach the setup page.

Then pick features on the setup page and sign in. Every question has a default and can be changed later. Details and what is not verified yet: [docs/setup.md](docs/setup.md).

## Roadmap

| When | What |
| --- | --- |
| Done in Dec 2026 | Study of readable quotas; router per chat turn; phone panel with chat; one real task delivered with evidence |
| Jan 2027 | Cards, memory and skill checks in real use; the list takes over from the reports; second verified task; first count of on-time delivery; failure drills; cloud trial |
| Feb–Mar | Orca trial; at least four weeks of real use; the eight-week check on 18 Feb |
| Apr–Jun | Public release only with evidence of value; Q2 review (runtime, and whether the panel also replaces the page on the computer) |

**Stop rules** ([ADR 0017](docs/adr/0017-zero-based-2027-strategy.md)): if two vendors give no reliable quota data, routing becomes advice only (automatic, measured over three days). After eight weeks, stop expanding unless at least ten comparable tasks beat a single-vendor baseline. If a vendor ships cross-vendor routing or a quota API, adopt it instead of ours.

## Verified and not verified

| Verified | Not verified yet |
| --- | --- |
| More than 1,900 unit tests; no test calls a real model | The share of tasks delivered on time: one real delivery (2026-12-22, checked by tests, accepted by the owner in the project chat) is not a rate. A task handed over from the phone all the way to delivery: no recorded run yet |
| Private and general agents run on the laptop; the leak audit reports 0 errors | That a general chat cannot read private transcripts (#48); searching private memory was tested on the laptop and finds nothing |
| ChatGPT and Claude allowance was read in 97% of the rounds in the three days to 2026-12-25; it depends on the Claude sign-in working | Muse allowance (no number in the last three days checked) |
| ChatGPT refused 0% of the legal eval prompts | What the [per-turn router](docs/router-per-turn.md) saves: it runs on the laptop since 2026-12-24, with too little use to say, and the owner's main chat keeps its hand-picked model |
| The secretary and the doctor run on the laptop; built-ins that failed real tests were replaced (web push → ntfy, `openclaw doctor --fix` → our doctor) | Recovery when something breaks in the middle of a task; the panel on a real phone; Orca on native Windows; the cloud trial; each vendor's terms for automatic dispatch |

## What is in here

| Component | Path | What it does |
| --- | --- | --- |
| Router | [`src/ai_workbench/router/`](src/ai_workbench/router/) | Picks an account per task from fresh quota readings; paces the strong model; unknown quota never dispatches ([docs](docs/router.md)) |
| Quota and spend ledger | [`router/usage.py`](src/ai_workbench/router/usage.py), [`router/attribution.py`](src/ai_workbench/router/attribution.py) | Whole-service quota and spend in plain words; splits the owner's own use from the platform's ([docs](docs/usage.md), [attribution](docs/attribution.md)) |
| Outcomes and evals | [`router/outcomes.py`](src/ai_workbench/router/outcomes.py), [`src/ai_workbench/evals/`](src/ai_workbench/evals/) | Records how dispatched work turned out and sends task types with high rework straight to the strong model; eval task format |
| Market scoreboard | [`evals/market/`](evals/market/matrix.toml) | Where we are ahead of or behind ChatGPT, Claude, Gemini and Muse, with sources; nothing is claimed before it is proven ([ADR 0035](docs/adr/0035-prove-it-against-the-market.md)) |
| Refusal reroute | [`evals/refusal.py`](src/ai_workbench/evals/refusal.py), [`router/legality.py`](src/ai_workbench/router/legality.py) | Measures over-refusal per model and reroutes legal requests; legality is a hard floor ([docs](docs/refusal-lane.md)) |
| Private / general memory | [`src/ai_workbench/scopes/`](src/ai_workbench/scopes/) | Two OpenClaw agents and a leak audit ([docs](docs/private-general.md)) |
| Secretary | [`src/ai_workbench/secretary/`](src/ai_workbench/secretary/) | Morning brief, zero-cost check-ins, commitments, pre-approved rules, phone push via ntfy ([docs](docs/secretary.md)) |
| Self-healing doctor | [`src/ai_workbench/doctor/`](src/ai_workbench/doctor/) | Health checks every 5 minutes, tiered repair, asks the owner only for the step it cannot do ([docs](docs/self-healing.md)) |
| Team mode | [`skills/team-mode/`](skills/team-mode/SKILL.md) | Lead, builder, reviewer from another vendor, tests as the judge; not in use; waits for the Orca trial |
| Phone panel | [`src/ai_workbench/panel/`](src/ai_workbench/panel/) | The owner's window on the phone: chat, dictation, photos and files, the task list, quota ([docs](docs/panel.md)) |
| Memory | [`plugins/facts/`](plugins/facts/) | One line per fact, only the few that fit a message ([docs](docs/facts.md)) |
| Config templates | [`config/templates/`](config/templates/) | Example settings; real values live in a private repository |

Decisions are in [`docs/adr/`](docs/adr/) (start with the five listed at the top). Plans we dropped, and why, are listed there too; old plans are kept in [`docs/archive/`](docs/archive/).

## Engineering practice

- **Issue → branch → PR → CI → review by another vendor's model (a second, independent Claude for Claude's work when GPT's allowance is short) → squash merge → SemVer release** ([CONTRIBUTING](CONTRIBUTING.md), [ADR 0005](docs/adr/0005-cross-model-review.md)). Each PR states what was verified, with the test or command, and what still is not.
- **Roles**: the owner is the Product Owner (what, priority, budget, acceptance); the model team decides how ([process](docs/process.md)).
- **CI**: ruff lint and format (including Bandit-style security rules), pytest with a coverage floor, gitleaks, a skill security scan, a PowerShell encoding check, a personal-data check, and a supply-chain job (pip-audit, CycloneDX SBOM). Third-party actions are pinned to commit SHAs.
- **Outside baseline**: the process is checked against Japan Digital Agency's AI-driven development guidebook v1.0, section by section ([mapping](docs/dg-guidebook-mapping.md), [ADR 0015](docs/adr/0015-digital-agency-guide-as-process-baseline.md)).

## Data boundary

This repository is public and holds no personal data: no memory, ledgers, real settings, eval tasks or sign-ins. Those live on the laptop or in a private repository, and CI fails if any of them appear here. See [docs/data-boundary.md](docs/data-boundary.md).

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
python scripts/scan_skills.py
python scripts/check_private_files.py
```

Requires Python 3.12+. Built for one setup (Windows laptop, ChatGPT Plus, Claude Pro); pre-1.0. The Windows install scripts are in [`scripts/windows/`](scripts/windows/). Progress: [issues](https://github.com/EMUARU/ai-workbench/issues), [CHANGELOG](CHANGELOG.md).

## License

[MIT](LICENSE)
