# Design meeting 2026-12-18: vendor-native first (ADR 0014)

- Trigger: the owner asked us to compare the strongest current AI development tools with what we are building and to adjust the strategy. The owner approved the direction and asked the team to meet, research and decide as much as possible itself.
- Input: [ADR 0014 draft](../adr/0014-vendor-native-first.md), the tool survey (private project files, 2026-12-18), the router code and template.
- Format: three independent reviewers who did not see each other's notes, then the lead merged the results. All three reviewers were Claude models; no GPT reviewer was available in the cloud session, so a cross-vendor review is still owed (ADR 0005, see the action list).

## Reviewers and verdicts

| Role | Focus | Verdict |
| --- | --- | --- |
| Architect | Consistency with ADRs 0002/0005/0010/0011/0013 and the router code | Accept with changes |
| PO advocate | Customization, budget, Claude quota guard, portfolio value | Accept with changes |
| Skeptic | Fact-checked the claims on the web; looked for missed risks | Accept with changes |

## Findings and decisions

| # | Finding | From | Decision |
| --- | --- | --- | --- |
| 1 | D3 misread ADR 0010: ChatGPT is `standard` tier without pacing, and nothing sets a reserve yet (`DEFAULT_PROVIDERS["chatgpt"]` has 0) | Architect | Fixed: reserve only, no pacing. Default 20% (stop 70 means the platform stops at 50%) in code, template and docs, so a missing config stays safe |
| 2 | 30% like Claude would starve Codex, which does the implementation work (0013) | Architect | 20% default; tune from ledger data |
| 3 | The secretary drains the same ChatGPT pool | Architect | ADR says secretary use counts as platform use |
| 4 | Codex automatic review must not count as the cross-vendor review of Codex work | Architect | Added to D2 |
| 5 | `codex exec --cloud` could bypass the router | Architect | D2: every call goes through the router and the ledger |
| 6 | ADR 0002 text still names the old wiring | Architect | 0002 gets a "refined by 0014" note |
| 7 | OpenUsage is macOS-only, so "port" is real work | Architect, Skeptic | Stated in D4 |
| 8 | D3, D5 and D7 must be owner-configurable defaults | PO advocate | Wording added |
| 9 | VPS cost not stated against the budget | PO advocate | D7: stays within the approved trial (host about US$18–22 a month), stops and asks if more |
| 10 | Who decides the reserve size? | PO advocate | Team sets the default (technical, reversible, configurable); the owner is told and can change it |
| 11 | Subagent claims overstated (12/15 only adds `--json` activity; 12/17 flags are undocumented) | Skeptic | Context wording softened |
| 12 | "Automatic PR review in Plus" not found in the changelog | Skeptic | The lead had read it on the Codex pricing page ("cloud integrations like automatic code review"); the claim now cites the pricing page |
| 13 | Claude cloud tasks on Pro, counted against limits: not fully verified | Skeptic | The lead read the official docs page: "available on Pro, Max, Ultra, Team, and Enterprise", and runs "count against your account's usage and limits". Confirmed |
| 14 | Cursor → Grok Build date not confirmed | Skeptic | The lead confirmed that cursor.com/pricing redirects to grok.com/pricing (302); the 11/30 date comes from news only |
| 15 | **Biggest risk:** vendor terms on automating subscription logins; dispatching across subscriptions can look like pooling | Skeptic | Added a "Vendor terms" consequence: only official clients, the owner's own accounts, nothing pooled or proxied, and the existing verifications cited. `auto_dispatch` per account is the kill switch; the weekly policy check watches for this |
| 16 | Every kept self-built part needs an acceptance test or eval as portfolio evidence | PO advocate | Already the rule (process.md, owner 2026-12-13); no change |

## Action items

- [ ] Router: ChatGPT owner reserve default 20%, with tests (separate PR).
- [ ] Laptop checks before the router relies on them (`needs-laptop`): `openclaw status --usage` on the shared pool; whether Codex cloud tasks count against it; whether ChatGPT's per-app limit for OpenClaw still exists.
- [ ] Cross-vendor review of ADR 0014 by GPT/Codex when the laptop session is next available (ADR 0005).
- [ ] Issues: OpenUsage probe port study; thin team-mode skill; narrower cloud trial scope.
