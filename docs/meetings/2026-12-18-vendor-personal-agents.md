# Design meeting 2026-12-18: vendor personal agents (ADR 0016)

- Trigger: the owner asked how the strategy should change given the newest consumer AI products.
- Input: product survey (private project files, 2026-12-18), ADRs 0003, 0012, 0013, 0014, `docs/data-boundary.md`.
- Format: the lead drafted; one independent Skeptic reviewer fact-checked the three most load-bearing claims on the web and challenged the decisions. Both are Claude models, so a cross-vendor review is owed (ADR 0005).

## Verdict: accept with changes

| # | Finding | Decision |
| --- | --- | --- |
| 1 | The source says only dot-started Codex/Work tasks count toward Plus; "all dots tasks" was overstated, and the extended usage is temporary | Reworded; ledger records only what is measurable, the rest is marked unmeasurable; ADR 0003 still applies |
| 2 | Excluding vendor agents from the share metric is fine, but the platform's remaining job could shrink to nothing | Added the weekly value test with a one-month review trigger |
| 3 | "Secretary unchanged" is vague once vendors ship briefings | Secretary limited to project work, with a sunset trigger |
| 4 | Dots connectors (Gmail, Calendar, Drive) leak more than chat memory | Rule: private-use accounts are not connected to vendor agents |
| 5 | Subscription-login routes are a terms risk | Covered by ADR 0014's vendor-terms rule and `auto_dispatch` kill switch; restated |
| 6 | Owner's region is unverified, yet verdicts depend on it | Recorded as an assumption, recheck on Gemini expansion |
| 7 | Reserve numbers should not move under the 48-hour rule | They change only after a week of real data |
| 8 | Several rows rest on secondary sources | Relabelled "secondary" |
| — | Gemini country list and Duet usage counting | Confirmed by the reviewer |

## Action items

- [ ] `data-boundary.md`: vendor memories and connectors are outside the private scope (this PR).
- [ ] Laptop check (`needs-laptop`): do OpenClaw's ChatGPT-login calls show up in ChatGPT memory?
- [ ] Weekly review template: vendor-agent drain question and the value-test count.
- [ ] Cross-vendor review of ADR 0016 by GPT/Codex at the next laptop session (ADR 0005).
