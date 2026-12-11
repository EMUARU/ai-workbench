# ai-workbench

一個「單一窗口」的個人 AI 工作台：在一個聊天網頁裡交辦工作，由平台自動分派給合適的 AI 模型，並記帳、記憶、評測。

聊天窗口使用現成的開源工具 [OpenClaw](https://docs.openclaw.ai/)，本 repo 只放自建的部分：

| 元件 | 資料夾 | 做什麼 |
| --- | --- | --- |
| 路由與額度帳本 | `src/ai_workbench/router/` | 依任務類型與剩餘額度決定派給哪個模型，並記錄用量 |
| 分層記憶 | `src/ai_workbench/memory/` | 長期偏好、專案脈絡、單次對話，分層存取 |
| 評測集執行器 | `src/ai_workbench/evals/` | 用固定題目比較模型，決定要不要換模型 |
| 自我修復 | `src/ai_workbench/doctor/` | 定時健康檢查，壞了自己重啟或修好，修不好才通知主人唯一一步（[說明](docs/self-healing.md)） |
| 主動祕書 | `src/ai_workbench/secretary/` | 晨報、白天檢查（沒新事不花額度）、追承諾、預先授權規則（[說明](docs/secretary.md)） |
| Skills | `skills/` | 給 AI 的工作說明（`SKILL.md`），清單在 [`skills/registry.md`](skills/registry.md) |
| OpenClaw plugins | `plugins/` | 只透過 OpenClaw 公開介面擴充，不修改本體 |
| 設定範本 | `config/templates/` | 設定檔範本；真正的設定不放這裡 |

## 這個 repo 不放什麼

這是**公開** repo。個人資料、記憶、帳本、評測題目、真正的設定、任何登入憑證，都放在另一個私有 repo 或本機，**絕不**進這裡。CI 會自動掃描洩漏的密鑰。

## 開發

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
python scripts/scan_skills.py
```

開發流程（issue → 分支 → PR → CI → 跨模型審查 → squash merge → 版本號）見 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 授權

[MIT](LICENSE)
