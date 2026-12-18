# 跨家分派規則（router）

自建三件之一。只決定「這件事交給哪一家」：ChatGPT／Codex、Claude、Muse、本機模型。同一家內換帳號、換模型交給 OpenClaw 內建的 model failover，這裡不重寫。

## 規則

1. **私密任務預設用雲端訂閱**（ChatGPT、Claude），不送到付費備用通道。`[dispatch] private_local_only = true` 時才只給本機。任務類型是 `private`，或任何類型加上 `--private`，都一樣。
2. 每種任務有偏好順序（`router.toml` 的 `[routes]`），由前往後找第一家能用的。帳號不寫死在程式裡：`[accounts.<id>]` 一節一個帳號，訂閱和 API 是兩個不同帳號（見下方「帳號」）。
3. 雲端的一家遇到下列任一情況就跳過：
   - 設定成不自動派工（`auto_dispatch = false`，Claude 要等 Gate 0 F 項驗證過才打開）；
   - 每週讀數不知道：帳本沒有、標了 unverified、已過重置時間、或超過 `stale_hours`（預設 1 小時，草 2026-12-13 的規則）；
   - 本週已用達停派門檻（預設 70%）；
   - 5 小時額度**已知**用了 95% 以上。5 小時讀數不明時不擋（Claude 手動讀數之間 5 小時視窗幾乎都過期），但會寫進派工理由。
4. `router.toml` 沒寫到的家不自動派：沒給設定檔時，內建預設和範本一樣，只有 ChatGPT 與本機會自動派，Claude、Muse 維持手動。
5. 全部跳過時**不自動派工**，把每一家的原因列給主人。平台自己派工時，「不知道」永遠不等於「可以派」（主人直接要的例外，見下方）。
6. 審查工作（`review`）一定要寫作者（`--author`），並跳過作者那一家，對應 CONTRIBUTING 的跨模型審查。`Codex`、`GPT`、`openai` 都算 ChatGPT 那一家，`anthropic` 算 Claude，大小寫不拘。

| 任務類型 | 預設順序 |
| --- | --- |
| `chat`、`research` | ChatGPT → Claude |
| `engineering` | ChatGPT（Codex）→ Muse → Claude |
| `hard`、`writing`、`review` | Claude → ChatGPT |
| `private` | ChatGPT → Claude |

## 用法

```bash
python -m ai_workbench.router hard --ledger ledger/quota-daily.csv --config router.toml
# 派給 Claude Pro：本週已用 48%，停派門檻 70%
python -m ai_workbench.router review --author claude --json
```

結束碼：0 已選定；2 沒有可自動派的家，窗口改問主人；3 找不到帳本檔（不會誤報成「沒有讀數」）。`notify = true`（Claude 預設）表示每次派工都在原對話附一行額度通知。

## 帳號

```toml
[accounts.claude]          # id 隨你取，[routes] 和帳本用同一個
kind = "subscription"      # subscription：看每週額度；api：按用量付錢
tier = "strong"            # strong／standard／light
pace = true                # 把強模型額度攤到整週
reserve_pct = 30           # 平台永遠不碰的部分，留給主人
stop_at_weekly_pct = 70
```

API 帳號（`kind = "api"`）一定要有 `monthly_cap_usd`，沒有上限、花費讀不到、或已到上限都不派。花費取 `spend.csv`（`--spend` 可指定）裡 `item` 是這個帳號、`scope` 是 `platform` 的本月列（月份依 `--tz`，預設台北）。本月一列都沒有算「不知道」，不算 0：每月要有一列，花 0 也寫 0。負數或看不懂的金額視為已達上限。

設定值看不懂就報錯、不猜：開關要寫 `true`／`false`（寫字串 `"true"` 會報錯，避免 `private_local_only` 被默默當成關），門檻要是合理範圍內的數字。

## 強模型額度不被弱模型的返工吃光

擔心的情況：便宜的模型先接，做不好再升到強模型，結果花得少、強模型額度卻提早用完。三道防線：

1. **配速**（`pace = true`）：平台可用的部分是「停派門檻減保留」，依本週已過的時間比例放行，多給 15% 彈性。週一就想用掉一半會被擋，排到後面；困難工作（`hard`）例外。不知道重置時間時保守處理，只接困難工作。拒答改派也套用配速。
2. **保留**（`reserve_pct`）：平台用到「停派門檻減保留」就停，剩下的留給主人自己用。ChatGPT 帳號預設也保留 20%（ADR 0014）：從 2026 年 12 月起，ChatGPT 聊天和 Codex 共用同一份額度，主人自己聊天和平台叫 Codex 做事會吃同一個池子，所以平台用到 70 − 20 = 50% 就停。ChatGPT 是一般等級，不做配速。數字可以在 `[accounts.chatgpt]` 改，寫 `reserve_pct = 0` 就是不保留。沒寫 `reserve_pct` 時，預設保留最多只佔停派門檻的一半，所以主人把門檻調低時，設定檔不會因此出錯，平台也還有額度可以用。
3. **看返工率直接給強模型**：`python -m ai_workbench.router.outcomes record <任務類型> <帳號> ok|rework|escalated` 記結果。某類工作在非強模型上 30 天內至少 5 次、返工（含升級）達 30% 時，這類工作直接排強模型，不再先繞一圈弱模型。門檻在 `[rework]`。

模擬（`scripts/simulate_router.py`，合成的一週，非真實帳本）：舊規則 Claude 在一週過了 3–5 天就碰到停派門檻、週末只剩 17–24% 給主人；新規則整週沒碰到門檻，週末留 35–39%，難題一樣全部有人做。真實帳本的驗證要在筆電上跑（`needs-laptop`）。

## 主人直接要的事不會被這些限制卡住

上面的門檻、保留、配速、關閉自動派工，都只管**平台自己背景派工**。主人直接要的事加 `--direct`：這些軟性限制不擋，讀數不明也照做（服務那邊真的用完會自己擋）。只有硬限制會擋：讀數顯示額度已用完（週 100%、5 小時 95% 以上），或 API 帳號沒設上限、本月花費不明、已到上限。硬限制一律先檢查，不會被前面的軟性限制蓋過。

被擋時不會默默拒絕，`line` 會列出精簡選項，一個選項一行，附剩多少、何時重置、品質、要不要花錢，第一個是建議：

```
現在沒有派工（Claude Pro：本週已用 25%，照進度現在應在 23% 以內，先只接困難工作）。你可以：
・說「現在就做」破例用 Claude（建議）：品質最好，週額度剩 75%，12/16 12:00 重置，不另外花錢
・排到 12/16 12:00 額度重置後再做：不花額度，要等
等你決定
```

主人說「這個重要，現在就做」時加 `--override`：一樣只略過軟性限制，每次都記在帳本旁的 `overrides.csv`，並附一行通知。要花更多錢（調高 API 上限、開付費通道）一定要主人明講，破例不算。

## 讀數從哪來

同一份 `quota-daily.csv`，見 [usage.md](usage.md)。Claude 目前要手動記，讀數過期時分派規則會保守地不派給 Claude。
