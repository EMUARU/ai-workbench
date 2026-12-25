# card-page（卡片的對話從它的紀錄開始）

每張卡片有自己的 OpenClaw 對話（[ADR 0027](../../docs/adr/0027-one-stream-per-space-short-sessions-behind.md)）。這個外掛在每一輪開始前，把那張卡片的紀錄（目標、已決定、目前、下一步、輪到誰）放在指示的最後面。內容由 `ai_workbench.secretary.commitments.page` 決定，小窗送出訊息前和清單改動後寫進 `cards.json`，這裡只讀。沒有依賴，不碰登入資料，不讀也不記錄訊息內容。

| 用到的 OpenClaw 公開介面 | 用途 |
| --- | --- |
| `before_prompt_build`（`appendSystemContext`） | 加上卡片的紀錄；自帶 1 秒逾時 |

只管名字像 `agent:main:card-c1226-1` 的對話，其他一律不動。讀不到檔案時照常回答，並在 OpenClaw 的紀錄寫一行。

## 安裝

先在暫存環境驗證（不碰正式的 Gateway，不呼叫真的模型）：

```bash
python scripts/e2e_cards.py --openclaw <openclaw 安裝資料夾>/openclaw.mjs
```

通過後才裝到正式環境：`openclaw plugins install <這個資料夾> --force`，再把設定填進 `openclaw.json`：

```json
{
  "plugins": {
    "entries": {
      "card-page": {
        "enabled": true,
        "hooks": { "allowConversationAccess": true, "allowPromptModification": true },
        "config": { "cardsFile": "<和 commitments.jsonl 同一個資料夾>/cards.json" }
      }
    }
  }
}
```

最後在 `secretary.toml` 的 `[panel]` 寫 `panel_cards = true`，重開小窗。
