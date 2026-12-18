# 測試與審查：AI 和人怎麼分工

> **English summary.** How tests and reviews work when AI writes the code (Digital Agency guidebook §2.2.7, §2.2.8, §2.3.7, §2.4 B): test-first with the human fixing the expected results, a four-layer test pyramid mapped to this repository's suites, the nine review points every AI-written change is checked against, and the false-pass traps reviewers look for.

## 1. 測試先行，期望值由人決定（§2.2.7）

寫程式的是模型，所以「測試通過」本身不證明什麼：模型可能把期望值改成它的實作結果。本專案的分工：

| 步驟 | 誰 | 做什麼 |
| --- | --- | --- |
| 1 | 主人 | 在 issue 寫**驗收條件**（可勾選、說清楚怎樣算完成）。這就是期望值的來源 |
| 2 | 工程者模型 | 照驗收條件先寫測試，**還不實作** |
| 3 | 主控／審查模型 | 對照驗收條件檢查測試的期望值；看不出來源的期望值退回。（指南這一步由人做；本專案由主人寫的驗收條件定案、由另一家模型核對，PR 列出對照） |
| 4 | 工程者模型 | 跑測試，**確認失敗**，把失敗輸出貼在 PR 或 commit 訊息 |
| 5 | 工程者模型 | 最小實作讓測試通過，**不改測試** |
| 6 | 工程者模型 | 重構，測試保持通過；重構和改行為分開 commit |

規則（也寫在 `AGENTS.md`）：

- 修 bug 先寫能重現的測試。
- 改沒有測試的舊程式，先補一個「固定現有行為」的測試（§2.2.9 ①）：把現在的輸入輸出照記下來當期望值，PR 註明「這是現況，不代表規格正確」。
- 認為期望值錯了：停下來，在 PR 寫理由，由主人決定。不准自己改期望值讓測試過。

## 2. 測試金字塔（§2.2.8）

| 層 | 內容 | 本 repo 的例子 | 跑在哪裡 |
| --- | --- | --- | --- |
| L1 純函式 | 計算、轉換、驗證 | `test_pacing`（配速）、`test_eval_task`、`test_scan_skills`、`test_private_files`、`test_ps1_encoding`、`test_release_notes` | CI |
| L2 彙總邏輯 | 多個函式組合的結果 | `test_usage`（用量總表）、`test_attribution`（誰用的上下界）、`test_dispatch`（分派）、`test_refusal`、`test_ledger` | CI |
| L3 外部依賴（假的） | 指令、檔案、推播、OpenClaw 輸出用假資料或暫存資料夾 | `test_secretary`、`test_doctor`、`test_lane`（改設定檔）、`test_scopes` | CI |
| L4 端到端 | 從手機交辦到結果回來的整段 | 只能在筆電上跑：#50（團隊模式）、#63（手機切片）、#48／#49 的驗收 | 筆電，標 `needs-laptop` |

CI **不呼叫任何真實模型**、不放登入憑證；L4 一律在筆電上做，結果貼回 issue。

## 3. AI 產出程式的審查必查 9 項（§2.3.7）

審查者（另一家模型，[ADR 0005](adr/0005-cross-model-review.md)）的 PR 留言逐項回答，沒問題寫「無」，不適用寫「不適用」：

1. **功能正確**：照驗收條件動作嗎？邊界情況（空值、時區、讀數過期、檔案不存在）？
2. **安全**：外部輸入有驗證嗎？錯誤訊息有沒有露內部細節？`ruff` 的 `S` 規則有沒有被 `noqa` 掉、理由合理嗎？
3. **效能**：不必要的迴圈、重複讀同一個檔、重複呼叫外部指令？
4. **可讀與好維護**：命名、和既有寫法一致、有沒有重複定義同名函式（ruff `F811` 會抓）？
5. **依賴**：新增的套件真的存在、授權可用、沒有已知弱點（CI 的 `pip-audit`）？
6. **資料結構與搬移**：帳本 CSV、設定檔、jsonl 格式改了嗎？舊資料讀得進來嗎？刪資料、改格式這種回不去的改動，有沒有寫搬移與還原方法？
7. **寫死的東西**：密鑰、帳號、機器網址、推播頻道有沒有寫進程式（CI 的 gitleaks 與個資檢查也會擋）？
8. **LLM 相關**：模型的輸出有沒有未驗證就拿去執行？讀過外部內容的步驟能不能做對外動作？給模型的權限是不是太大？
9. **維運**：出事時 log 或通知看得出原因嗎？會花錢或花額度的路徑有上限嗎（[owner-budget-controls](owner-budget-controls.md)）？

## 4. 常見的假通過（§2.4 B ②）

審查時特別看：

- 測試沒有斷言，或只斷言「沒有丟例外」。
- 期望值是照實作結果抄的（看 commit 順序：測試是不是在實作之後才改）。
- 把會失敗的測試加 `skip`、`xfail`，或刪掉。
- mock 掉了要測的那段本身。
- 外面有正確答案的計算（花費、額度百分比），除了測試還要拿一筆真實讀數對一次，結果寫在 PR。

## 5. 改動規模（§2.3.1 ②）

超過 10 個檔案或 300 行（不含測試資料）的 PR：拆小；拆不了就在 PR 寫原因，審查時分段看。
