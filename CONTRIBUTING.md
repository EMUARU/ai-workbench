# 開發流程

> **English summary.** Open an issue with goal, checkable acceptance criteria and out-of-scope. Branch from `main`, one issue per branch. Open a PR from the template, listing what was verified (test name or command) and what was not. CI must pass (lint, test, secrets, skills/privacy). A model other than the author reviews it (a second, independent Claude when GPT's allowance is short). PRs are squash-merged after review and CI, with the owner's approval (per PR or standing); versions follow SemVer and every PR adds a CHANGELOG line. Never commit secrets or personal data ([data boundary](docs/data-boundary.md)). Be kind: see the [Code of Conduct](CODE_OF_CONDUCT.md).

本 repo 照正式團隊流程開發。寫程式的通常是 AI（Claude、Codex、Muse），但流程和人類團隊一樣。

## 1. 先開 issue

每件工作都先有一張 issue，用 `.github/ISSUE_TEMPLATE` 的範本，至少寫：

- **目標**：一句話說明要解決什麼。
- **驗收條件**：可勾選的清單，寫清楚「怎樣算完成」。
- **不做的事**：範圍外的事情。

## 2. 開分支

從最新的 `main` 開分支，一個 issue 一條分支：

- `feat/<issue號>-<簡述>`、`fix/<issue號>-<簡述>`、`docs/...`、`chore/...`
- AI 工作階段可用工具指定的分支名稱（例如 `claude/...`）。

## 3. 開 PR

- 用 PR 範本，填上 `Closes #<issue號>`，逐項對照驗收條件。
- Assignee 和 Reviewer 都設為 `@EMUARU`。
- 一個 PR 只做一件事；保持小而可審。

## 4. CI 必須通過

`main` 有分支保護，以下檢查全部通過才能合併：

| 檢查 | 內容 |
| --- | --- |
| `lint` | `ruff check` 與 `ruff format --check` |
| `test` | `pytest`（只跑單元測試，不呼叫任何真實模型）＋覆蓋率，低於 `pyproject.toml` 的 `fail_under` 就失敗 |
| `secrets` | gitleaks 掃描整個 PR 的歷史，防止密鑰洩漏 |
| `skills` | `scripts/scan_skills.py`：skill 安全掃描，並核對 `skills/registry.md`；`check_ps1_encoding.py`；`check_private_files.py`：個人資料（記憶檔、帳本、機器網址、推播頻道）不得進公開 repo |

另有 `Supply chain` 工作流程（每個 PR 與每週一次）：`pip-audit` 查已知弱點，並產生 CycloneDX 格式的 SBOM（在 Actions 的 artifact 下載）。第三方 Actions 一律用 commit SHA 固定版本（`tests/test_workflows.py` 會檢查）。

CI 裡**不放任何登入憑證**。需要真實模型的測試只在本機跑。

## 5. 跨模型審查

審查者**是和作者不同的模型**：

| 作者 | 審查者 |
| --- | --- |
| Claude | Codex 或 GPT |
| Codex / GPT | Claude |
| Muse | Codex 或 Claude |

例外（主人 2026-12-25 同意）：GPT 額度不夠時，Claude 的工作可以由**另開的一個 Claude** 獨立審查，只給它改動和驗收條件，不給作者的推理。PR 要寫明是「另一個 Claude 審查」，不能寫成跨模型審查（[ADR 0005](docs/adr/0005-cross-model-review.md)）。

審查結果以 PR 留言記錄，開頭註明審查的模型，並逐項回答 [docs/testing.md](docs/testing.md) 的 9 項必查。測試先行、期望值來自驗收條件的分工也見同一份文件。最多退回兩次；兩次都不過，就把分歧寫進 PR，由平台選出較好的版本並說明原因。

## 6. Squash merge

- 只允許 squash merge，合併後自動刪除分支。
- squash 後的 commit 訊息用 [Conventional Commits](https://www.conventionalcommits.org/)：`feat: ...`、`fix: ...`、`docs: ...`、`chore: ...`。

## 7. 版本與 CHANGELOG

- 版本號用 [SemVer](https://semver.org/)：`vMAJOR.MINOR.PATCH`。1.0 之前，MINOR 代表新功能或不相容改動，PATCH 代表修正。
- 每個 PR 都在 [CHANGELOG.md](CHANGELOG.md) 的 `Unreleased` 區塊加一行。
- 發版時，在 PR 裡把 `pyproject.toml` 與 `src/ai_workbench/__init__.py` 的版本號改成新版本，並把 CHANGELOG 的 `Unreleased` 內容移到新的 `## [X.Y.Z] - 日期` 段落。
- 合併後，`Release` 工作流程會自動打 `vX.Y.Z` 標籤，並用 CHANGELOG 那一段建立 GitHub Release。版本號沒變就不會發版。

## 8. 安全規則

- 不提交任何密鑰、token、OpenClaw 備份或個人資料。`.gitignore` 和 CI 會擋，但第一道防線是自己。
- 外部 skill 一律固定版本，安裝前要過安全掃描與審查（見 `skills/README.md`）。
- 讀過外部內容的 AI 只能產出草稿；對外動作要經人核准。
