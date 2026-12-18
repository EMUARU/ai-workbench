# ai-workbench

[繁體中文](README.zh-TW.md)

A personal, single-window AI workbench: one chat page (phone or laptop) where work is handed off, routed to a suitable model across the subscriptions already paid for, tracked against quota and budget, and checked by tests and by a second model.

The chat window itself is [OpenClaw](https://docs.openclaw.ai/), self-hosted and reached over Tailscale. The guiding rule is **reuse what already works, build only what does not exist** ([ADR 0002](docs/adr/0002-self-build-only-three-things.md)). This repository holds the self-built parts.

```
 phone ─┐ (Tailscale, no public endpoint)
 laptop ┴─► OpenClaw web UI ──► ChatGPT / Codex   chat, research, routine engineering
                    │      ├──► Claude            hard problems, writing, reviews (paced, owner reserve)
                    │      ├──► Muse              manual, until its usage can be read
                    │      └──► paid lane (off)   owner switch, monthly cap (ADR 0009)
                    │
                    └─ this repo: router (who gets the task) · usage ledger · eval tasks
                                  team-mode skill · self-healing doctor · proactive secretary
```

## What is in here

| Component | Path | What it does |
| --- | --- | --- |
| Cross-provider router | [`src/ai_workbench/router/`](src/ai_workbench/router/) | Picks a provider per task type from fresh quota readings; stops at 70% weekly use; unknown quota never dispatches ([docs](docs/router.md), [ADR 0003](docs/adr/0003-unknown-quota-never-dispatches.md)) |
| Usage ledger | [`src/ai_workbench/router/usage.py`](src/ai_workbench/router/usage.py) | Whole-service quota and spend in plain words; names every provider it cannot read and why ([docs](docs/usage.md)) |
| Owner vs platform usage | [`src/ai_workbench/router/attribution.py`](src/ai_workbench/router/attribution.py) | Splits each quota and bill between the owner's own use and the platform's: exact from provider bills and OpenAI's per-app numbers, otherwise bounds that never overstate certainty ([docs](docs/attribution.md)) |
| Refusal reroute | [`src/ai_workbench/evals/refusal.py`](src/ai_workbench/evals/refusal.py), [`router/legality.py`](src/ai_workbench/router/legality.py) | Measures which subscription model over-refuses legal requests; reroutes to the least-refusing one; a legality floor is never crossed; an optional paid lane is off until the owner switches it on, with a monthly cap ([docs](docs/refusal-lane.md)) |
| Private / general memory | [`src/ai_workbench/scopes/`](src/ai_workbench/scopes/) | Two OpenClaw agents: general chats see only general memory, private chats see both; an audit checks seven leak paths; conversations are never indexed as memory ([docs](docs/private-general.md)) |
| Eval task format | [`src/ai_workbench/evals/`](src/ai_workbench/evals/) | Validates our own eval tasks; [promptfoo](https://www.promptfoo.dev/docs/providers/openclaw/) runs them |
| Team-mode workflow | [`skills/team-mode/`](skills/team-mode/SKILL.md) | Lead, builder in its own git worktree, reviewer from a different provider, tests as the judge |
| Self-healing doctor | [`src/ai_workbench/doctor/`](src/ai_workbench/doctor/) | Health checks every 5 minutes, tiered repair, asks the owner only for the one step it cannot do ([docs](docs/self-healing.md)) |
| Proactive secretary | [`src/ai_workbench/secretary/`](src/ai_workbench/secretary/) | Morning brief, zero-cost check-ins, commitments, pre-approved rules, phone push via ntfy ([docs](docs/secretary.md)) |
| Config templates | [`config/templates/`](config/templates/) | Example settings; real values live in a private repo |

## Engineering practice

- **Issue → branch → PR → CI → review by a different model → squash merge → SemVer release** ([CONTRIBUTING](CONTRIBUTING.md), [ADR 0005](docs/adr/0005-cross-model-review.md)). Each PR states what was verified, with the test or command, and what still is not.
- **Roles**: the owner is the Product Owner (what, priority, budget, acceptance); the model team decides how ([process](docs/process.md)). Work arrives as user stories with acceptance criteria.
- **CI**: ruff lint and format (including Bandit-style security rules), pytest with a coverage floor (no real model calls), gitleaks, a skill security scan, a PowerShell encoding check, a personal-data check, and a supply-chain job (pip-audit, CycloneDX SBOM, weekly re-check). Third-party actions are pinned to commit SHAs.
- **Decisions are recorded** in [`docs/adr/`](docs/adr/).
- **Outside baseline**: the process is checked against Japan Digital Agency's AI-driven development guidebook v1.0 (2026-12-17), section by section ([mapping](docs/dg-guidebook-mapping.md), [ADR 0015](docs/adr/0015-digital-agency-guide-as-process-baseline.md)).
- **Built-ins are tested before they are trusted.** Two have been replaced so far after failing on real hardware (web push → ntfy, `openclaw doctor --fix` → our doctor), and one gap was traced to source (OpenClaw cannot read Claude usage from a setup-token sign-in).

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

Requires Python 3.12+. The Windows install scripts are in [`scripts/windows/`](scripts/windows/).

## Status

Pre-1.0 and built for one person's setup (Windows laptop, ChatGPT Plus, Claude Pro). The build plan and its progress are tracked in the [issues](https://github.com/EMUARU/ai-workbench/issues) and [CHANGELOG](CHANGELOG.md).

## License

[MIT](LICENSE)
