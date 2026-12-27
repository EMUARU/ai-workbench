# 每輪對話也走分派規則：OpenClaw `before_model_resolve`（#88）

聊天的每一輪依新鮮的額度讀數選模型。判斷在 Python 的 `ai_workbench.router.hints`；OpenClaw 外掛 [`plugins/per-turn-router`](../plugins/per-turn-router/README.md) 只讀它寫好的小檔案。**預設關閉；主人的筆電 2026-12-24 起打開，主對話照主人固定的模型。**

研究的依據是 OpenClaw 官方文件 `openclaw/openclaw` 的 `docs/`，commit `ed6485f`（2026-12-19）。2026-12-22 在雲端用真的 OpenClaw 2026.12.10（筆電的版本）和 2026.12.17 加假模型伺服器實測，結果在「實測」一節。

## 規則

1. `[per_turn.models]` 列出聊天可以用哪些訂閱帳號、各用哪個模型。列進去就是同意聊天用它，和背景派工的 `auto_dispatch` 無關。每個帳號只對應一個 OpenClaw provider，對不上就報錯，所以不會看著 ChatGPT 的額度卻送到 Claude。在 `[per_turn.providers]` 自己寫的對應（例如 `chatgpt = "claude-proxy"`）會照寫的相信，程式查不出它背後是哪一家。
2. 依 `[routes]` 的順序，選第一個還在平台那條線以下的帳號（停派門檻減保留，有配速的看進度）。
3. 都超過線時，主人的聊天可以用保留額度，因為保留本來就是留給主人的。到停派門檻（預設 70%）為止，之後不改模型。`allow_past_stop = true` 才會用到額度用完（週 100%、5 小時 95%）。
4. 讀數不明或過期的帳號不選。全部不明就不改模型。日期在未來超過 5 分鐘、或看不懂日期的讀數，可能正是「已用完」那一筆，所以那個額度視窗當成不明並停止自動派（背景派工也一樣），直到帳本後面寫進一筆正常的讀數（細節見 `docs/router.md`「讀數的時間不對」）。
5. 主人在對話裡用選單或 `/model` 選過模型，就照主人的，不改。只管一輪的指令列 `--model` 看不出來，會照樣改。
6. 只管主人自己的聊天輪次。排程、心跳、子代理回報不經過這裡；平台派的工作仍走 `python -m ai_workbench.router`，不明就不派。

| 情境 | 結果 |
| --- | --- |
| ChatGPT 10%、Claude 10% | ChatGPT |
| ChatGPT 55%（線是 50%）、Claude 10% | Claude |
| 兩家都過線、還沒到 70% | 順序在前的那家，用保留額度 |
| 兩家都到 70% | 原本設定的模型 |
| ChatGPT 的 5 小時額度滿了 | Claude，到 ChatGPT 的 5 小時視窗重置為止 |
| 讀不到額度、祕書沒在跑、檔案壞了 | 原本設定的模型 |
| 選到的模型掛了 | 這一輪退回原本的模型，之後 15 分鐘不再選它 |

## 開啟方式

1. `router.toml` 填 `[per_turn]`（範本 `config/templates/router.example.toml`）。
2. `secretary.toml` 的 `[paths]` 填 `router_config` 和 `route_hints`；`[quota] usage_refresh_min` 維持預設的 30（原因見「空檔」）。
3. 安裝外掛，照 [`plugins/per-turn-router/README.md`](../plugins/per-turn-router/README.md)。

關掉：`[per_turn] enabled = false`，下次讀額度時生效，在那之前已寫好的檔案仍有效，最久到 `stale_hours`（預設 1 小時）；要立刻生效就跑一次 `python -m ai_workbench.router.hints`，或停用外掛。

## 文件寫了什麼

| 事實 | 出處 |
| --- | --- |
| `before_model_resolve` 在選模型前執行，可回傳 `providerOverride`、`modelOverride`、`fallbacksOverride` | `plugins/hooks/prompt-and-session.md` |
| 它只收到這一輪的提示和附件資訊，沒有對話紀錄 | 同上；`concepts/agent-loop.md`「Pre-session (no `messages`)」 |
| 不給 `fallbacksOverride` 就保留設定好的備援順序；給 `[]` 代表選的模型失敗就整輪失敗 | 同上；`concepts/model-failover.md` |
| 覆寫只影響這一輪，不改設定，也不改對話選定的模型；對話的模型鎖和管理者的限制仍然有效 | `plugins/hooks/prompt-and-session.md` |
| 這個 hook 沒有預設逾時；丟錯或逾時就「記 log、繼續」 | `plugins/hooks/reference.md` 的逾時表（歸在「Other asynchronous hooks」） |
| 管理者可以設 `plugins.entries.<id>.hooks.timeouts.before_model_resolve`（毫秒，最多 600000）；逾時只停止等待，不會中斷同步的 JavaScript | `plugins/hooks/reference.md` |
| 這一輪被取消或被新的一輪取代後才回來的結果會被丟掉 | `releases/2026.11.10.md` |

## 設計

1. 祕書每次讀完用量就用 `router.hints` 寫 `route-hints.json`：每個 OpenClaw 代理該用哪一家、哪個模型，再加上一個到期時間 `valid_until`。
2. `valid_until` = 這次選擇用到的讀數（選到的那家和排在前面被跳過的，每週和 5 小時都算）中最早過期或重置的時間。規則和 `docs/router.md` 第 3 條一樣：讀數太舊就不派。
3. 外掛在 `before_model_resolve` 用非同步方式讀這個檔案（限制大小），檢查格式、`現在 < valid_until`、那一家在**訂閱白名單**裡。三項都通過才回傳 `providerOverride`／`modelOverride`，否則回傳空的，OpenClaw 用原本設定的模型。
4. 外掛回傳 `fallbacksOverride` = 原本的模型，加上主人已設定的備援。**這和 12-19 的研究結論相反**：實測不回傳時，選到的模型一失敗，整輪就失敗。同一家內換帳號是另一層機制，不受影響（ADR 0014）。
5. 外掛不碰任何登入資料，只回傳名稱。登入還是 OpenClaw 自己管。

外掛不在每一輪啟動 Python。Windows 上啟動一次 Python 要幾百毫秒，讀一個小檔案只要幾毫秒。

## 為什麼這樣可行（依主人的規則先證明）

設 h 為外掛的回傳，H 為 `route-hints.json`，t 為這一輪的時間。

- **性質 1：絕不用過期讀數改模型。** 外掛只在 t < `valid_until` 時覆寫，而 `valid_until` ≤ 讀數時間 + `stale_hours`。所以有覆寫時，讀數年齡 = t − 讀數時間 < `stale_hours`。這和平台派工用的新鮮度規則一樣。
- **性質 2：每輪多出的延遲有上限。** 這個 hook 沒有預設逾時，所以外掛註冊時自己帶 `timeoutMs: 1000`，主人不必設；`hooks.timeouts.before_model_resolve` 可以覆寫。每輪多出的等待 ≤ 1 秒。外掛裡沒有同步的大量運算（檔案上限 64 KB），因為逾時打斷不了同步程式。
- **性質 3：出錯時只會回到原本的模型。** 檔案不存在、格式錯、過期、外掛丟錯、逾時，結果都是「沒有覆寫」，OpenClaw 用設定的模型。選到的模型自己失敗時，備援清單的第一個就是原本的模型。這就是 ADR 0017 說的「主人的對話 fail-open」。平台自己派的工作不經過這個外掛，仍然走 `python -m ai_workbench.router`，不明就不派（fail-closed）。
- **性質 4：不會選到付費帳號。** 兩道檢查：`[per_turn.models]` 寫了 API 帳號或付費備用通道（ADR 0009）就報錯；外掛只換到 `allowedProviders` 裡的 provider。前提是那個 provider 在 OpenClaw 裡只登入訂閱：同一個 `openai` 也可以掛 API 金鑰，開啟前要檢查。
- **性質 5：主人在對話裡選的模型優先。** hook 本身會蓋掉主人用 `/model` 選的模型（實測），所以外掛先讀這個對話的 `modelOverrideSource`，是 `user` 或 `default` 就不改；讀不到也不改。
- **性質 6：模型壞掉時，慢的輪次有上限。** OpenClaw 對 500 錯誤會重試 7–8 次才換備援，實測 65–90 秒。外掛記下失敗，`cooldownMinutes`（預設 15）內不再選那個模型（同一輪重試成功才提早解除），所以每個冷卻期最多一輪慢（同時進行的輪次除外）。
- **主人看得到。** 換回原本的模型、或選到的模型失敗時，OpenClaw 會在對話裡多放一行「Selected model … restored」或「Model switched from …」（實測）。
- **換來換去的次數有上限。** 選擇只在檔案重寫、檔案到期、冷卻開始或結束時改變，不會每輪跳動。每換一次，新模型要重讀整段對話，提示快取用不到。
- **空檔。** 祕書每 30 分鐘醒一次，每輪工作 w 分鐘（讀額度約 3–4 分鐘）。`usage_refresh_min = 60` 時兩次讀數相隔約 60 + 2w 分鐘，但讀數 60 分鐘就過期，所以每小時有幾分鐘回到原本的模型，可能換過去又換回來。設 30 時相隔約 30 + w，只要 w < 30 就沒有空檔。
- **兩次讀數之間會多用多少。** 這段時間主人聊 n 輪，每輪最多用掉週額度的 c 個百分點，讀數最多從 s 變成 s + n·c。多用的都是主人自己的聊天，不是平台；平台仍受 `docs/router.md` 的上限管。**c 還沒量過**，一月的額度研究要量。

`tests/test_hints.py` 用 Hypothesis 隨機輸入檢查性質 1、4 和「有可用帳號就一定選得出來」；`tests/per_turn_router.test.mjs` 檢查外掛的每一條。

## 實測（2026-12-22，雲端，Linux）

`scripts/e2e_per_turn.py` 用暫存資料夾開一個真的 Gateway、用官方指令安裝外掛、從網頁聊天用的 `chat.send` 送訊息，再從對話紀錄確認真的有回答，模型是本機的假伺服器。Gateway 最多等 300 秒（`--start-wait` 可改；筆電忙的時候量到 117 秒）。2026.12.10 和 2026.12.17 各 9 項全過：

| 檢查 | 2026.12.10 | 2026.12.17 |
| --- | --- | --- |
| 沒有檔案、讀數超過 1 小時、沒列入的代理：原本的模型 | 過 | 過 |
| ChatGPT 過線換 Claude；有空間時同一段對話換回來 | 過 | 過 |
| 主人用 `/model` 選過：不改；別的對話照常 | 過 | 過 |
| Claude 掛掉：由原本的模型回答 | 過，65–73 秒 | 過，85–90 秒 |
| 下一輪直接用原本的模型 | 過，2.5 秒 | 過，2.8 秒 |

另外用探測外掛確認：hook 收得到 `agentId`（分得出一般和私密代理）；卡住 1 秒後放行、丟錯時照常回答。

外掛的判斷時間（只算讀檔和檢查）：中位數 0.19 毫秒，99% 在 0.51 毫秒內（5000 次）。

## zeroapi

zeroapi（MIT）用同一個 hook，但規則是固定的、不看額度。我們只借「用這個 hook 換模型」這個做法，不複製程式，所以不需要附它的授權聲明。真的複製任何一段時，要在檔案開頭和 `docs/attribution.md` 註明 MIT 與出處。

私密代理：代理名稱是 `private` 時只能走 `private` 規則，寫成別的就報錯，否則 `private_local_only` 會被繞過。用別的名字的私密代理要自己填 `private`，程式認不出來。沒有建議時 OpenClaw 會用代理原本的模型，所以要讓私密內容不出筆電，私密代理原本的模型也必須是本機的（`python -m ai_workbench.scopes audit --local-only` 會檢查）。

## 未驗證（要筆電）

1. 真的 ChatGPT、Claude 訂閱：換過去能不能正常回答、額度用完時錯誤長什麼樣、多久換到備援。筆電的 Claude 額度是經 `claude-cli` 讀的；聊天若也走這個執行環境，這條路徑沒有測過。
2. `openai`、`anthropic` 兩個 provider 在筆電上只登入訂閱、沒有 API 金鑰（性質 4 的前提）。
3. Windows：整條路徑還沒有跑過（筆電上兩次都沒能開始）。要確認安裝外掛、一邊寫檔一邊讀檔、每輪多出的延遲。先跑 `scripts/e2e_per_turn.py`，它不碰正式的 Gateway。
4. 每輪對話用掉的週額度 c，以及長對話換模型多花多少。
5. 主人在對話裡明確選「預設模型」時，OpenClaw 記的和選單裡的「Default」一樣，外掛分不出來，兩種都當成主人選的（`defaultPickMeansAuto = true` 可以改）。
6. ADR 0017 要求重試、子代理、背景工作也經過分派規則。這個外掛只管主人的聊天輪次，OpenClaw 自己排程的輪次仍用設定的模型。
