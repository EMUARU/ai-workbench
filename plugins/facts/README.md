# facts（一件事一行的記憶）

規則、證明、量測和安裝見 [docs/facts.md](../../docs/facts.md)。沒有依賴，不連網，不呼叫模型，記錄檔不寫訊息內容。

| 檔案 | 做什麼 |
| --- | --- |
| `store.js` | 讀寫 `facts.md`：取代、刪除、換位置、復原 |
| `find.js` | 一則訊息該帶哪幾條 |
| `words.js` | 主人說了什麼、一條事實是不是來自主人的話 |
| `facts.js` | 一輪對話和工具的規則（誰能存、私密先問、專案範圍） |
| `cli.mjs` | 主人和小窗自己看和改 |
| `private-words.json` | 和 `ai_workbench.scopes.sensitive` 同一份字詞，有測試比對 |

| 用到的 OpenClaw 公開介面 | 用途 |
| --- | --- |
| `before_prompt_build` | 看主人這則訊息，帶上相關的事實；限時 1 秒 |
| `registerTool` | 工具 `facts`：查、存、刪 |

需要 OpenClaw 2026.12.10 以上和 Node 20 以上。

邏輯放在外掛裡而不是 `src/ai_workbench/`：每則訊息都要跑，另外啟動一個 Python 太慢。
