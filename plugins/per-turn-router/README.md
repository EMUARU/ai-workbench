# per-turn-router（每輪聊天自動選模型）

判斷在 `src/ai_workbench/router/hints.py`，這裡只讀它寫好的 `route-hints.json`，換這一輪的模型。規則、證明和未驗證的事見 [docs/router-per-turn.md](../../docs/router-per-turn.md)。沒有依賴，不碰登入資料，不記錄訊息內容。

| 用到的 OpenClaw 公開介面 | 用途 |
| --- | --- |
| `before_model_resolve` | 換這一輪的 provider、模型和備援；自帶 1 秒逾時 |
| `model_call_ended` | 模型失敗後冷卻 |
| `runtime.agent.session.getSessionEntryAsync` | 看主人有沒有在這個對話選過模型 |
| `runtime.config.current` | 保留主人已設定的備援 |

需要 OpenClaw 2026.12.10 以上。`before_model_resolve` 屬於能讀對話內容的 hook，所以安裝時要同意 `conversationAccess`；外掛不使用訊息內容。

## 安裝

先在暫存環境驗證（不碰正式的 Gateway，不呼叫真的模型）：

```bash
python scripts/e2e_per_turn.py --openclaw <openclaw 安裝資料夾>/openclaw.mjs
```

通過後才裝到正式環境：

```bash
openclaw plugins install <這個資料夾> --force
```

再把設定填進 `openclaw.json`：

```json
{
  "plugins": {
    "entries": {
      "per-turn-router": {
        "enabled": true,
        "config": {
          "hintsFile": "D:\\AI_Workbench\\secretary-state\\route-hints.json",
          "allowedProviders": ["openai", "anthropic"]
        }
      }
    }
  }
}
```

| 設定 | 預設 | 意思 |
| --- | --- | --- |
| `hintsFile` | 必填 | `secretary.toml` 的 `route_hints` 同一個路徑 |
| `allowedProviders` | 必填 | 可以換到哪些 provider；只放只登入訂閱的 |
| `cooldownMinutes` | 15 | 某一家失敗後多久不再選它 |
| `defaultPickMeansAuto` | `false` | `true`：在對話裡選「Default」就恢復自動 |

停用：`openclaw plugins disable per-turn-router`。
