# 跨家分派規則（router）

自建三件之一。只決定「這件事交給哪一家」：ChatGPT／Codex、Claude、Muse、本機模型。同一家內換帳號、換模型交給 OpenClaw 內建的 model failover，這裡不重寫。

## 規則

1. **私密資料只給本機模型**，雲端一律跳過。任務類型是 `private`，或任何類型加上 `--private`，都一樣。
2. 每種任務有偏好順序（`router.toml` 的 `[routes]`），由前往後找第一家能用的。
3. 雲端的一家遇到下列任一情況就跳過：
   - 設定成不自動派工（`auto_dispatch = false`，Claude 要等 Gate 0 F 項驗證過才打開）；
   - 每週讀數不知道：帳本沒有、標了 unverified、已過重置時間、或超過 `stale_hours`（預設 1 小時，草 2026-12-13 的規則）；
   - 本週已用達停派門檻（預設 70%）；
   - 5 小時額度**已知**用了 95% 以上。5 小時讀數不明時不擋（Claude 手動讀數之間 5 小時視窗幾乎都過期），但會寫進派工理由。
4. `router.toml` 沒寫到的家不自動派：沒給設定檔時，內建預設和範本一樣，只有 ChatGPT 與本機會自動派，Claude、Muse 維持手動。
5. 全部跳過時**不自動派工**，把每一家的原因列給主人。「不知道」永遠不等於「可以派」。
6. 審查工作（`review`）一定要寫作者（`--author`），並跳過作者那一家，對應 CONTRIBUTING 的跨模型審查。`Codex`、`GPT`、`openai` 都算 ChatGPT 那一家，`anthropic` 算 Claude，大小寫不拘。

| 任務類型 | 預設順序 |
| --- | --- |
| `chat`、`research` | ChatGPT → Claude |
| `engineering` | ChatGPT（Codex）→ Muse → Claude |
| `hard`、`writing`、`review` | Claude → ChatGPT |
| `private` | 本機 |

## 用法

```bash
python -m ai_workbench.router hard --ledger ledger/quota-daily.csv --config router.toml
# 派給 Claude Pro：本週已用 48%，停派門檻 70%
python -m ai_workbench.router review --author claude --json
```

結束碼：0 已選定；2 沒有可自動派的家，窗口改問主人；3 找不到帳本檔（不會誤報成「沒有讀數」）。`notify = true`（Claude 預設）表示每次派工都在原對話附一行額度通知。

## 讀數從哪來

同一份 `quota-daily.csv`，見 [usage.md](usage.md)。Claude 目前要手動記，讀數過期時分派規則會保守地不派給 Claude。
