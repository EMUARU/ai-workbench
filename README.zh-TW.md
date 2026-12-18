# ai-workbench

[English](README.md)

一個「單一窗口」的個人 AI 工作台：在一個聊天網頁裡交辦工作，由平台自動分派給合適的 AI 模型，並記帳、評測。

聊天窗口使用現成的開源工具 [OpenClaw](https://docs.openclaw.ai/)。原則是**現成的做得好就直接用，只自建三件**：跨家額度帳本與分派規則、我們自己的評測題目、團隊模式的流程設定。記憶、同一家內換模型、子代理、自動更新、提示注入隔離都用 OpenClaw 內建，評測執行用 [promptfoo](https://www.promptfoo.dev/docs/providers/openclaw/)。每個內建功能都要先實測過才依賴，測不過就換掉（例如 OpenClaw 網頁推播收不到，已換成 ntfy）。詳見 [架構概要](docs/architecture.md)。

本 repo 放的部分：

| 元件 | 資料夾 | 做什麼 |
| --- | --- | --- |
| 跨家額度帳本與分派規則 | `src/ai_workbench/router/` | 依任務類型與剩餘額度決定派給哪一家（GPT／Claude／Muse），記錄用量，Claude 週額度 70% 停派 |
| 評測題目格式 | `src/ai_workbench/evals/` | 題目的格式與檢查；題目本身在私有 repo，執行交給 promptfoo |
| 團隊模式流程 | `skills/team-mode/` | 主控、工程者（獨立 worktree）、另一家模型審查、測試當裁判 |
| 自我修復 | `src/ai_workbench/doctor/` | 定時健康檢查，壞了自己重啟或修好，修不好才通知主人唯一一步（[說明](docs/self-healing.md)） |
| 主動祕書 | `src/ai_workbench/secretary/` | 晨報、白天檢查（沒新事不花額度）、追承諾、預先授權規則（[說明](docs/secretary.md)） |
| Skills | `skills/` | 給 AI 的工作說明（`SKILL.md`），清單在 [`skills/registry.md`](skills/registry.md) |
| OpenClaw plugins | `plugins/` | 只透過 OpenClaw 公開介面擴充，不修改本體 |
| 設定範本 | `config/templates/` | 設定檔範本；真正的設定不放這裡 |

## 這個 repo 不放什麼

這是**公開** repo。個人資料、記憶（OpenClaw 的 USER.md、MEMORY.md、每日筆記）、帳本、評測題目、真正的設定、任何登入憑證，都放在另一個私有 repo 或本機，**絕不**進這裡。CI 會掃描密鑰，也會擋下個人檔案與機器網址。詳見 [資料界線](docs/data-boundary.md)。重要決定記在 [docs/adr/](docs/adr/)。

## 開發

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
python scripts/scan_skills.py
python scripts/check_private_files.py
```

開發流程（issue → 分支 → PR → CI → 跨模型審查 → squash merge → 版本號）見 [CONTRIBUTING.md](CONTRIBUTING.md)。流程以日本數位廳《AI 駆動開発実践ガイドブック》v1.0 為外部依據，逐章對照見 [docs/dg-guidebook-mapping.md](docs/dg-guidebook-mapping.md)。

## 授權

[MIT](LICENSE)
