# 跨家分派規則（router）

自建三件之一。只決定「這件事交給哪一家」：ChatGPT／Codex、Claude、Muse、本機模型。同一家內換帳號、換模型交給 OpenClaw 內建的 model failover，這裡不重寫。

## 規則

1. **私密資料只給本機模型**，雲端一律跳過。
2. 每種任務有偏好順序（`router.toml` 的 `[routes]`），由前往後找第一家能用的。
3. 雲端的一家遇到下列任一情況就跳過：
   - 設定成不自動派工（`auto_dispatch = false`，Claude 要等 Gate 0 F 項驗證過才打開）；
   - 每週讀數不知道：帳本沒有、標了 unverified、已過重置時間、或超過 `stale_hours`（預設 24 小時）；
   - 本週已用達停派門檻（預設 70%）；
   - 5 小時額度已用 95% 以上。
4. 全部跳過時**不自動派工**，把每一家的原因列給主人。「不知道」永遠不等於「可以派」。
5. 審查工作（`review`）一定跳過作者那一家，對應 CONTRIBUTING 的跨模型審查。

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

沒有可派的家時結束碼是 2，窗口據此改問主人。`notify = true`（Claude 預設）表示每次派工都在原對話附一行額度通知。

## 讀數從哪來

同一份 `quota-daily.csv`，見 [usage.md](usage.md)。Claude 目前要手動記，讀數過期時分派規則會保守地不派給 Claude。
