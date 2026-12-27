# ai-workbench

[English](README.md)

> **目標：盡可能主動幫我正確完成我的事。**（主人的原話）

**主人在各家 AI 代理之上的「老闆層」。** 給同時付了好幾家 AI 訂閱的人：決定每件工作交給哪個代理、讓強模型的額度撐到重置、有證據才算交付、私密記憶不讓一般對話看到。

## 一頁看懂這個產品

**給誰用。** 同時付了好幾家 AI 訂閱（例如 ChatGPT Plus 和 Claude Pro），而且真的把工作交給它們的人。目前唯一的使用者是這個 repo 的主人。

**要解決的問題。** 每家的代理只在自己家裡運作。結果是每件事都要自己挑模型、強模型的額度週中就用完、代理說「做好了」卻不知道是不是真的好了、也管不了哪段對話看得到哪些記憶。

**價值：為了這個目標的三個承諾。**

| 承諾 | 怎麼做到 |
| --- | --- |
| 額度不浪費 | 每件工作交給有額度、又適合的帳號；額度讀數不明就不自動派；強模型配速到重置，並保留一份給主人 |
| 交付有證據 | 以測試判定是否完成，不信工人自己說「成功」；另一家模型審查；對外動作（寄送、合併、push）等主人同意 |
| 私密不外流 | 私密和一般對話是兩個代理、各自記憶；稽核檢查外洩路徑 |

**成功指標。** 交辦的工作中，準時、附可檢查的證據、主人不用追問就完成的比例（[ADR 0013](docs/adr/0013-reliability-first-and-delivery-metric.md)）。

**範圍界線。** 先服務單一使用者。單人版證明有價值之前，不做多使用者功能（[ADR 0019](docs/adr/0019-position-as-a-product.md)）。

## 架構

```
 入口     手機 ─┐ Tailscale（不開公開端點）
          筆電 ─┴─► 自製手機小窗：聊天、任務、額度
                    OpenClaw 網頁介面（電腦上用，同一段對話）
                             │
 老闆層   本 repo：分派規則 · 額度帳本 · 交付證據 · 私密／一般分開 · 祕書 · 自我修復
 （自建）                    │
 執行層   OpenClaw（runtime、記憶、子代理）     Claude Code、Codex（Orca：2 月試用）
                             │
 模型     訂閱：ChatGPT Plus（含 Codex）· Claude Pro · Muse（手動）
          付費通道：預設關、主人開關、有月上限
```

只自建老闆層；runtime 和寫程式的工作區都用現成的開源產品，不重寫（[ADR 0018](docs/adr/0018-boss-layer-above-orca.md)）。現在全部跑在主人的筆電；2027 年 1 月試一個月雲端主機，只放非私密工作。詳見 [架構概要](docs/architecture.md)。

## 自己裝一份

裝在你自己的電腦，用你自己的 ChatGPT 或 Claude 訂閱。從 v0.6.0 開始，[下載頁](https://github.com/EMUARU/ai-workbench/releases/latest) 有安裝檔：

- **Windows**：執行 `AI-Workbench.exe`，不用系統管理員。它沒有簽章，Windows 會說「不明的發行者」，按「其他資訊」→「仍要執行」。
- **Linux**（Python 3.12 以上）：下載 `install.sh`，執行 `sh install.sh`。沒有螢幕的主機也可以，它會告訴你怎麼連到設定頁。

接著在設定頁選功能、登入帳號，就可以用。每一題都有預設，之後隨時能改。細節和還沒驗證的部分：[安裝與設定](docs/setup.md)。

## 路線圖

| 時間 | 內容 |
| --- | --- |
| 2026-12 已完成 | 研究哪幾家額度讀得到；每輪聊天自動選模型；可以聊天的手機小窗；一件真實工作附證據交付 |
| 2027-01 | 卡片、記憶、技能檢查實際使用；任務清單接手報告；第二件驗證過的工作；第一次算準時交付比例；故障演練；雲端試用 |
| 2–3 月 | Orca 試用；至少四週實際使用；2 月 18 日八週檢查 |
| 4–6 月 | 有價值的證據才公開發布；Q2 檢討（runtime，以及小窗要不要也取代電腦上的頁面） |

**停止規則**（[ADR 0017](docs/adr/0017-zero-based-2027-strategy.md)）：兩家讀不到可靠額度時，分派只給建議不自動派（每三天滾動計算，自動生效）；八週後若沒有至少十件可比較的工作勝過單一廠商，就停止擴充；廠商自己推出跨家分派或額度 API，就改用它的。

## 已驗證與未驗證

| 已驗證 | 還沒驗證 |
| --- | --- |
| 超過 1,900 個單元測試，沒有任何測試呼叫真實模型 | 準時交付的比例：只有一次真實交付（2026-12-22，測試驗過、主人在專案對話採用），還不能算比例。從手機交辦一路到交付：還沒有完整紀錄 |
| 私密和一般兩個代理在筆電上線，外洩稽核 0 錯誤 | 一般對話讀不到私密的對話紀錄（#48）；私密記憶在筆電實測過，搜不到 |
| 到 2026-12-25 的三天，ChatGPT 和 Claude 的額度 97% 的時候讀得到；Claude 要登入有效才行 | Muse 額度（最近檢查的三天都沒有數字） |
| ChatGPT 合法評測題拒答率 0% | 每輪自動選模型省了多少：2026-12-24 起在筆電上執行，用得還太少；主人的主對話照自己選的模型，不換 |
| 祕書和自我修復在筆電運行；實測不合格的內建功能已換掉（網頁推播 → ntfy、`openclaw doctor --fix` → 我們的 doctor） | 工作做到一半出事時能不能接回來；真的手機上的小窗；Orca 在原生 Windows；雲端試用；各家條款是否允許自動派工 |

## 本 repo 有什麼

| 元件 | 資料夾 | 做什麼 |
| --- | --- | --- |
| 分派規則 | `src/ai_workbench/router/` | 依新鮮的額度讀數選帳號；強模型配速；讀數不明不自動派（[說明](docs/router.md)） |
| 額度與花費帳本 | `router/usage.py`、`router/attribution.py` | 整體用量白話報表；分開主人自己用的和平台用的（[說明](docs/usage.md)） |
| 結果與評測 | `router/outcomes.py`、`src/ai_workbench/evals/` | 記錄派出的工作結果，重做率高的類型直接交給強模型；評測題格式 |
| 和市面產品比 | [`evals/market/`](evals/market/matrix.toml) | 對 ChatGPT、Claude、Gemini、Muse 哪裡贏、哪裡輸，附來源；還沒證明的不說（[ADR 0035](docs/adr/0035-prove-it-against-the-market.md)） |
| 拒答改派 | `evals/refusal.py`、`router/legality.py` | 量各模型過度拒答，合法要求改派；合法性是硬底線（[說明](docs/refusal-lane.md)） |
| 私密／一般記憶 | `src/ai_workbench/scopes/` | 兩個 OpenClaw 代理與外洩稽核（[說明](docs/private-general.md)） |
| 祕書 | `src/ai_workbench/secretary/` | 晨報、沒新事不花額度、追承諾、預先授權規則、ntfy 推播（[說明](docs/secretary.md)） |
| 自我修復 | `src/ai_workbench/doctor/` | 每 5 分鐘健康檢查、分級修復，只把做不到的那一步交給主人（[說明](docs/self-healing.md)） |
| 團隊模式 | `skills/team-mode/` | 主導、實作、另一家審查、測試當裁判；沒有在用，等 Orca 試用 |
| 手機小窗 | `src/ai_workbench/panel/` | 主人在手機上的窗口：聊天、用說的、照片和檔案、任務清單、額度（[說明](docs/panel.md)） |
| 記憶 | `plugins/facts/` | 一件事一行，每則訊息只帶相關的幾條（[說明](docs/facts.md)） |
| 設定範本 | `config/templates/` | 範本；真正的設定在私有 repo |

決策在 [docs/adr/](docs/adr/)（先讀最上面列的五份），放棄了哪些計畫、為什麼，也列在那裡；舊計畫保留在 [docs/archive/](docs/archive/)。

## 這個 repo 不放什麼

這是**公開** repo。個人資料、記憶、帳本、評測題目、真正的設定、任何登入憑證，都在私有 repo 或本機，**絕不**進這裡，CI 會擋。詳見 [資料界線](docs/data-boundary.md)。

## 開發

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
python scripts/scan_skills.py
python scripts/check_private_files.py
```

開發流程（issue → 分支 → PR → CI → 另一家模型審查（GPT 額度不夠時，Claude 的工作由另一個 Claude 審）→ squash merge → 版本號）見 [CONTRIBUTING.md](CONTRIBUTING.md)。流程以日本數位廳《AI 駆動開発実践ガイドブック》v1.0 為外部依據，逐章對照見 [docs/dg-guidebook-mapping.md](docs/dg-guidebook-mapping.md)。

## 授權

[MIT](LICENSE)
