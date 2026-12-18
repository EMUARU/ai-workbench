# 0015. Japan Digital Agency's AI-driven development guidebook is the process baseline

- Status: Accepted (2026-12-18)
- Related: [0004](0004-public-code-private-data.md), [0005](0005-cross-model-review.md), [0013](0013-reliability-first-and-delivery-metric.md)

## Context

Almost every line in this repository is written by AI models (Claude, Codex, Muse). Our process (issue → branch → PR → CI → review by a different model) was designed from our own experience, without an outside reference to check it against. On 2026-12-17 Japan's Digital Agency published 《AI 駆動開発実践ガイドブック》 v1.0 ([PDF](https://www.digital.go.jp/assets/contents/node/basic_page/field_ref_resources/e2a06143-ed29-4f1d-9c31-0f06fca67afc/d6556305/20261217_resources_standard_guidelines_guideline_01.pdf)), a 96-page government standard on how to develop software with AI tools. Its four principles are safety first, human-centred, quality-oriented and continuous improvement. It is concrete: agent config files, permission and sandbox settings (with Claude Code as the example), MCP checks, CI order, review checklists, TDD split between AI and human, AI usage logs and incident handling.

## Decision

- Use the guidebook as the outside baseline for how this project is built. Where the repository and the guide differ, we follow the guide unless the mapping says why not.
- The mapping lives in [`docs/dg-guidebook-mapping.md`](../dg-guidebook-mapping.md): each relevant section → where it is implemented here, the gap, or why it does not apply.
- Sections written for government organisations (procurement, outsourcing contracts, CAIO reporting, legal breach notification by public bodies) are adapted to a one-owner project, not copied: the owner plays every role the guide assigns to a person (PM, security officer, approver).
- Gaps are closed one PR per item under issue #71.

## Consequences

- Process changes now cite a guide section, which reviewers can check.
- The guide says its tool settings date quickly; the mapping records the date it was checked and is reviewed when a tool's docs change.
- Some recommendations cost money or need the laptop (managed settings, WSL2 sandbox); those are listed as gaps with the reason, not claimed as done.
