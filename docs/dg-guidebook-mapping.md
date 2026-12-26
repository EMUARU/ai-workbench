# 對照：日本數位廳《AI 駆動開発実践ガイドブック》v1.0

> **English summary.** Section-by-section mapping of Japan Digital Agency's AI-driven development guidebook (v1.0, 2026-12-17) to this repository: what is already in place, what each gap-closing PR adds (issue #71), and what does not apply to a one-owner project and why. Checked against the guide on 2026-12-18. Decision: [ADR 0015](adr/0015-digital-agency-guide-as-process-baseline.md).

來源：デジタル庁〈AI 駆動開発実践ガイドブック〉第 1.0 版，2026-12-17，[PDF](https://www.digital.go.jp/assets/contents/node/basic_page/field_ref_resources/e2a06143-ed29-4f1d-9c31-0f06fca67afc/d6556305/20261217_resources_standard_guidelines_guideline_01.pdf)。下方「§」都是指南的章節編號。

**怎麼讀**：✅ 已有　🔧 由 #71 底下的 PR 補上（AGENTS.md／CLAUDE.md：#73；權限設定與 hook、MCP 檢查：#74；CI：#76；測試與審查：#83；使用紀錄與事故處理：#84），**合併後才算做到**　⏳ 已知缺口，寫明原因　➖ 不適用（公部門專屬）

**角色對應**：指南裡的 PM、資安負責人、核准者、AI 推進負責人，在本專案都是主人（草，產品負責人）；「開發者」是 AI 模型團隊（見 [process.md](process.md)）。

## 1. 基本方針與治理（第 1 章）

| § | 指南要求 | 本 repo | 狀態 |
| --- | --- | --- | --- |
| 1.2.2 | 四個方針：安全第一、以人為中心、品質導向、持續改善 | 安全：[data-boundary](data-boundary.md)、讀過外部內容只能出草稿；人：主人決定、模型只提案（[process](process.md)）；品質：跨模型審查（[ADR 0005](adr/0005-cross-model-review.md)）＋測試；改善：ADR 與 CHANGELOG | ✅ |
| 1.3.2 | 依機密程度決定什麼能輸入 AI | 公開碼／私有資料分 repo（[ADR 0004](adr/0004-public-code-private-data.md)）、私密與一般記憶分開（[private-general](private-general.md)）、CI 擋個資 | ✅ |
| 1.4.1 | 誰對什麼負責 | 主人＝產品負責人與核准者；模型團隊＝實作；審查者優先用另一家模型，GPT 額度不夠時，Claude 的工作可由另開的一個 Claude 審（ADR 0005） | ✅ |
| 1.4.2 | 外包商適用 | 無外包 | ➖ |
| 1.4.3 | AI 使用紀錄：日期、工具與模型、指示摘要、輸入資料等級、產出採用與否、PR／commit、代理執行的指令與人工核准 | PR 已記作者模型與審查模型；🔧 補上紀錄欄位與保存規則 [ai-usage-log](ai-usage-log.md)、PR 範本加欄位 | 🔧 |
| 1.4.4 | 發現不當使用 | 併入事故處理 | 🔧 |
| 1.4.5、2.4 C | AI 相關事故：停用→保全證據→通報→升級→記錄→法定通報→調查→防止再發→恢復 | 🔧 [incident-response](incident-response.md)：一人專案版本，附 AI 特有事故例與撤銷金鑰步驟 | 🔧 |
| 1.5.1 | 代理設定檔、提示詞也是交付物，放在組織管理的 repo | skills、規則範本、設定範本都在 repo；🔧 `AGENTS.md`／`.claude/settings.json` 進 repo | 🔧 |
| 1.6.3–1.6.5 | 品質保證、量化品質、品質目標 | 每個驗收條件有測試；🔧 CI 量覆蓋率並設下限 | 🔧 |
| 1.6.6 | 弱點診斷與已知弱點 | Dependabot；🔧 CI 加依賴弱點掃描 | 🔧 |
| 1.6.8 | 著作權與授權 | MIT；外部 skill 固定版本並審查（[skills](../skills/README.md)）；🔧 SBOM 列出依賴 | 🔧 |
| 1.7.5 | AI 工具費用估算：PoC 量單價 → ×件數×1.5–2 緩衝 → 每把金鑰月上限與超額提醒 → 算入審查工時 | 月預算 US$60、上限 US$100；付費通道預設關、月上限 US$5（[ADR 0009](adr/0009-owner-controlled-paid-lane.md)）；花費帳本與提醒（[owner-budget-controls](owner-budget-controls.md)）；強模型配速（[ADR 0010](adr/0010-pace-strong-quota.md)） | ✅（以訂閱為主，單件 token 成本尚未量測 ⏳） |
| 1.7.6 ① | 先調查 → 確認方針 → 實作 → 由另一個代理驗證 | 團隊模式（[team-mode](../skills/team-mode/SKILL.md)）：任務單、工程者、另一家審查、測試當裁判 | ✅ |
| 1.7.6 ② | 停止規則：同一方法失敗兩次就停，回頭調查或問人 | 團隊模式「最多退回兩次」；🔧 寫進 `AGENTS.md` 讓每個代理都讀到 | 🔧 |
| 1.7.6 ③ | 完成以「驗證」定義，不是「AI 說做好了」 | PR 列出已驗證（附指令／測試名）與未驗證；[ADR 0013](adr/0013-reliability-first-and-delivery-metric.md) 主指標要有證據 | ✅ |
| 1.8 | 工具選定與採購 | 本專案的工具選擇見各 ADR；採購流程 | ➖（採購） |

## 2. 實務設定（第 2 章）

| § | 指南要求 | 本 repo | 狀態 |
| --- | --- | --- | --- |
| 2.1.2 ① | 指示的正本只有一份：`AGENTS.md`，`CLAUDE.md` 用 `@AGENTS.md` 引用 | 以前沒有 | 🔧 `AGENTS.md`＋`CLAUDE.md` |
| 2.1.2 ② | 200 行以內，細節拆到路徑規則或 skills | 🔧 有測試檢查行數 | 🔧 |
| 2.1.2 ④ | 重要邏輯（費用計算、認證、權限）寫明改動前的確認步驟 | 🔧 `AGENTS.md`：分派規則、帳本、付費通道、祕書常設規則 | 🔧 |
| 2.1.2 ⑥ | 個人設定（`CLAUDE.local.md`、`settings.local.json`）不進 Git | 🔧 `.gitignore` | 🔧 |
| 2.1.2 ⑦ | 組織強制設定用 managed settings | 一人專案、無組織管理端 | ⏳（改用專案設定＋hook；見 agent-permissions） |
| 2.1.2 ⑧、2.3.3 ⑩ | 外部來的設定、hook、MCP、skills 先看過再用 | 外部 skill 固定版本＋掃描＋審查 | ✅ |
| 2.2.7 | TDD 分工：AI 先寫測試 → **人**確定期望值 → 確認失敗 → 最小實作 → 重構 | 🔧 [testing](testing.md)：期望值由驗收條件（主人寫的）決定，AI 不得為了過測試改期望值 | 🔧 |
| 2.2.8 | 測試金字塔 L1 純函式 → L2 彙總 → L3 外部依賴用 mock → L4 E2E | 🔧 [testing](testing.md) 把現有測試對到四層；L4 需要筆電（`needs-laptop`） | 🔧 |
| 2.3.1 ① | 自動執行的權限分級；不用「全部略過」模式 | 🔧 `.claude/settings.json` 關掉 bypassPermissions；`.codex/config.toml` 用 workspace-write＋on-request | 🔧 |
| 2.3.1 ② | 代理不得直接 push main；外部動作要人核准；超過 10 檔或 300 行要加審查點 | main 有分支保護且 enforce_admins；🔧 hook 擋 push 到 main 與強制 push；PR 範本加改動規模 | 🔧 |
| 2.3.1 ③ | 提示注入：外部內容當資料，讀過外部內容後的工具呼叫要人核准 | 規則有寫：讀過外部內容的代理只能出草稿（team-mode、CONTRIBUTING §8）。但**沒有技術強制**：工具不會自動標記「讀過外部內容」再擋後續動作，靠流程與權限規則的「詢問」 | ✅ 規則／⏳ 強制 |
| 2.3.2 | 權限規則＋沙箱＋hook 三層 | 🔧 前兩層＋hook；沙箱在原生 Windows 不能用（Claude Code 官方文件），筆電要改用 WSL2 才有 | 🔧／⏳ |
| 2.3.3 | MCP 等外部連線 12 項檢查 | 🔧 檢查表併入 [agent-permissions](agent-permissions.md) | 🔧 |
| 2.3.5 | RAG／索引資料的權限繼承、派生資料同等級 | 對話不進記憶（[ADR 0008](adr/0008-conversations-are-not-memory.md)）、私密索引只給私密代理、`scopes audit` | ✅ |
| 2.3.6 ① | 分支保護 | main：必須 PR、四項檢查必過、enforce_admins、禁止 force push | ✅ |
| 2.3.6 ③ | 每個 PR：lint、SAST、密鑰掃描、依賴弱點掃描、覆蓋率 | lint（ruff）、SAST（ruff 的 `S` 規則，即 flake8-bandit 的 Bandit 規則移植）、gitleaks、Dependabot；🔧 覆蓋率、pip-audit | 🔧 |
| 2.3.6 ④ | 規則型 SAST＋AI 掃描，結果核准者看得到 | 跨模型審查留 PR 留言；不是每個 PR 自動觸發 | ⏳（以人工啟動的跨模型審查代替，尚未自動化） |
| 2.3.6 ⑤ CICD-SEC-8 | 第三方 Actions 用 commit SHA 固定 | 以前用 `@v4` 這類標籤 | 🔧 |
| 2.3.6 ⑥ | 每個 PR 產生 SBOM（CycloneDX／SPDX） | 🔧 CycloneDX | 🔧 |
| 2.3.6 ⑦ | CBOM（加密使用清單） | 本 repo 不自己做加密 | ➖ |
| 2.3.7 | AI 產出程式審查必查 9 項 | 🔧 寫進 [testing](testing.md) 與 PR 範本 | 🔧 |
| 2.4 A ④ | 外包驗收 | 無外包 | ➖ |
| 2.4 B ④ | 可用性與無障礙 | 小窗已在用（#63），無障礙檢查還沒做；做的時候照 B ④ 驗收 | ⏳ |
| 2.4 D | AI 可讀文件：檔頭說明目的、ADR、設定檔進 repo | ADR 0001–0032；設定檔進 repo 🔧 | ✅／🔧 |

## 不適用的理由

政府採購（1.8.3）、外包契約與驗收（1.4.2、2.4 A ④）、向 CAIO 或個人情報保護委員會通報（1.4.5 第 3、5 步）都假設有組織和法定義務。本專案只有一位主人、沒有外包、不處理第三方個資，所以這些步驟改寫成「主人自己做的那一步」，寫在事故處理文件裡，而不是照抄。

## 維護

指南自己說工具設定變得很快（§2.1.1、§2.3.2）。每次改權限設定或換工具時，重查官方文件並更新這份對照的日期。
