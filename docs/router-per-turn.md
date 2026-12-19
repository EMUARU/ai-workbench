# 每輪對話也走分派規則：OpenClaw `before_model_resolve` 研究（#88）

只做研究，沒有程式（issue #88 的範圍）。依據是 OpenClaw 官方文件 `openclaw/openclaw` 的 `docs/`，commit `ed6485f`（2026-12-19）：`plugins/hooks/prompt-and-session.md`、`plugins/hooks/reference.md`、`concepts/model-failover.md`、`concepts/agent-loop.md`。沒有在筆電實跑。

## 結論

**採用，但自己寫一個很薄的外掛，不抄 zeroapi 的程式。** 分派的判斷留在 Python 的 `router`；外掛只讀 `router` 事先寫好的一份小檔案，換成 OpenClaw 的 provider／model。時程照 ADR 0017：二到三月做。在那之前要先在筆電確認下面「未驗證」的四件事。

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

1. `router` 每次讀完用量（祕書每小時一次）就寫 `route-hints.json`：`chat` 這種任務該給哪一家、哪個模型，再加上一個到期時間 `valid_until`。
2. `valid_until` = 選到那一家的讀數時間 + `stale_hours`，而且不晚於它的重置時間。規則和 `docs/router.md` 第 3 條一樣：讀數太舊就不派。
3. 外掛在 `before_model_resolve` 用非同步方式讀這個檔案（限制大小），檢查格式、`現在 < valid_until`、那一家在**訂閱白名單**裡。三項都通過才回傳 `providerOverride`／`modelOverride`，否則回傳空的，OpenClaw 用原本設定的模型。
4. 外掛**不回傳 `fallbacksOverride`**，OpenClaw 同一家內的備援照常運作（ADR 0014）。
5. 外掛不碰任何登入資料，只回傳名稱。登入還是 OpenClaw 自己管。

外掛不在每一輪啟動 Python。Windows 上啟動一次 Python 要幾百毫秒，讀一個小檔案只要幾毫秒。

## 為什麼這樣可行（依主人的規則先證明）

設 h 為外掛的回傳，H 為 `route-hints.json`，t 為這一輪的時間。

- **性質 1：絕不用過期讀數改模型。** 外掛只在 t < `valid_until` 時覆寫，而 `valid_until` ≤ 讀數時間 + `stale_hours`。所以有覆寫時，讀數年齡 = t − 讀數時間 < `stale_hours`。這和平台派工用的新鮮度規則一樣。
- **性質 2：每輪多出的延遲有上限。** 設 `hooks.timeouts.before_model_resolve = T`。非同步讀檔受 T 限制，所以每輪多出的等待 ≤ T；我們取 T = 1000 毫秒。**不設 T 就沒有上限**（文件：這個 hook 沒有預設逾時），所以安裝說明一定要寫。外掛裡不能有同步的大量運算，因為逾時打斷不了同步程式。
- **性質 3：出錯時只會回到原本的模型。** 檔案不存在、格式錯、過期、外掛丟錯、逾時，結果都是「沒有覆寫」，OpenClaw 用設定的模型。這就是 ADR 0017 說的「主人的對話 fail-open」。平台自己派的工作不經過這個外掛，仍然走 `python -m ai_workbench.router`，不明就不派（fail-closed）。
- **性質 4：不會進付費通道。** 白名單只放訂閱的家，付費備用通道（ADR 0009）不在裡面。所以就算外掛分不出這一輪是私密還是一般對話（見「未驗證」），也不會把對話送到付費 API。
- **兩次讀數之間會多用多少。** 讀數間隔 R（預設 60 分鐘），這段時間主人聊了 n 輪，每輪最多用掉週額度的 c 個百分點。某一家在讀數 s < 停派門檻 p 時被選上，下一次讀數最多是 s + n·c。要保證主人的保留額度不被這段吃掉，需要 p + n·c ≤ 100 − 保留。例如 p = 70、保留 20，則 n·c ≤ 10：一小時 20 輪時，每輪要 ≤ 0.5 個百分點。**c 還沒量過**（`docs/proofs/service-team.md` 裡每件工作的額度也還沒量），所以一月的額度研究要順便量每輪對話的 c；量出來不夠的話，就把 R 縮短，或在接近 p 時提早讓 `valid_until` 到期。

## zeroapi

zeroapi（MIT）用同一個 hook，但規則是固定的、不看額度。我們只借「用這個 hook 換模型」這個做法，不複製程式，所以不需要附它的授權聲明。真的複製任何一段時，要在檔案開頭和 `docs/attribution.md` 註明 MIT 與出處。

## 未驗證（要筆電）

1. 筆電上的 OpenClaw 版本有沒有這個 hook，以及外掛怎麼安裝。文件是 2026-12-19 的；`fallbacksOverride` 是 2026.10.10 加的。
2. hook 的 `ctx` 有沒有 agent 或 session 的識別，能不能分出私密和一般對話。分不出來時只用性質 4 保護。
3. 主人用 `/model … -s` 指定模型時，hook 的覆寫誰優先。文件只寫「對話的模型鎖仍然有效」，我們要的是主人指定的優先（`docs/router.md`「主人直接要的事」）。
4. Windows 上每輪實際多出的延遲，以及每輪對話用掉的額度 c。
