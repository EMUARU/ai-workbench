# secretary（OpenClaw 接線）

祕書的邏輯在 `src/ai_workbench/secretary/`（可單元測試），這裡說明它怎麼接到 OpenClaw：

| 用途 | 用到的 OpenClaw 公開介面 |
| --- | --- |
| 晨報、晚間收尾、週回顧 | `openclaw automations add --session isolated --message ...` |
| 白天檢查有新事時叫代理 | `openclaw system event --mode now --text ...`（只在有新事時呼叫） |
| 祕書規則 | workspace 的 `AGENTS.md`（standing orders），由 `secretary orders --write` 產生 |

白天檢查**不用** automations 的觸發腳本（`--trigger-script`）：在 OpenClaw 2026.12.8 上，
每次評估都讓 Gateway 主執行緒卡住約 3 分鐘（2026-12-11 實測）。改由背景程序
`python -m ai_workbench.secretary watch` 自己每 30 分鐘檢查。不修改 OpenClaw 本體。
說明見 [docs/secretary.md](../../docs/secretary.md)。
