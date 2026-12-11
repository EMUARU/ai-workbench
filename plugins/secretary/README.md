# secretary（OpenClaw 接線）

祕書的邏輯在 `src/ai_workbench/secretary/`（可單元測試），這裡只放接到 OpenClaw 的部分：

| 檔案 | 用到的 OpenClaw 公開介面 |
| --- | --- |
| `checkin-trigger.template.js` | Automations 的 condition trigger（`--trigger-script`）：回傳 `fire:false` 時不跑模型 |

排程由 `scripts/windows/install-secretary.ps1` 用 `openclaw automations add` 建立；
行為規則由 `secretary orders --write` 寫進 workspace 的 `AGENTS.md`（standing orders）。
不修改 OpenClaw 本體。說明見 [docs/secretary.md](../../docs/secretary.md)。
