# Changelog

格式依 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本號依 [SemVer](https://semver.org/)。

## [Unreleased]

### Changed

- 小窗唸回覆的微軟聲音預設改成曉伊：主人聽過三個女聲後，另外兩個不夠自然（#63）

### Added

- `scripts/e2e_private_transcripts.py`（#48）：用真的 OpenClaw 和假的模型確認一般對話讀不到私密對話；預設值會漏，我們的設定不會。ADR 0014、0016 註明「沒有別人按額度跨訂閱派工」在寫程式這塊已經不成立
- 角色聲音的完整版不再一直占著電腦的記憶體（#63）：30 分鐘沒唸、或記憶體不夠時就還給電腦，不夠時也不載入
- 角色聲音的完整版快了 3.6 倍（#63）：RTX 4060 筆電上，說 1 秒的話從算 1.56 秒降到 0.43 秒，音質設定不變
- 操作電腦畫面的確認規則，只有設計、還沒做（ADR 0036）：主人沒允許過的按鈕一律先問，允許很短，視窗關掉、內容改過或事情做完就失效，不靠按鈕上的字，所以中文、日文也攔得住；計分板多了「操作電腦」和「操作手機」兩項
- 角色聲音可以接著一段錄音往下說（#63，ADR 0025）：`characters.toml` 多了 `said`、`sound_ja`、`said_ja`、`timbre` 和 `credit`，中文日文各用自己的錄音；`scripts/voice_server.py` 用完整的模型在這台電腦的顯示卡上唸，有自己的 Python
- 技能把關補洞（ADR 0029、0030，GPT 補審）：用安裝程式裝的電腦，doctor 也會看自學的資料夾，背景自學只存草稿；自學資料夾裡讀過的技能也會被移走；多了 `skills retire`，下架的版本不會自己回來
- 和市面產品比的計分板（ADR 0035）：`python -m ai_workbench.evals.market evals/market/matrix.toml` 列出對 ChatGPT、Claude、Gemini、Muse 哪裡贏、輸、不知道，輸的就是待辦；每個 PR 和每週一自動跑，不呼叫模型
- 小窗可以用自己做的角色聲音唸，中文和日文同一個人（#63，ADR 0025）：`panel_characters` 指定資料夾（預設沒有），在這台電腦上跑；顯示卡忙的時候自動換回 `panel_speaker` 的聲音
- 小窗開著聊天時，每分鐘請 OpenClaw 更新一次模型清單，隔一陣子後的第一句不用再等它（#63）；不呼叫模型，不花額度
- 對話時直接開口就能插話（#63，ADR 0025）：先暫停、聽懂了才算；「嗯」、雜音、聽到自己唸的會接著唸，同一段最多誤停兩次；「外觀」可以關
- 祕書的常設規則說明小窗的對話模式（#63），只在 `panel_voice` 打開時；更新後要跑 `secretary orders --write`
- 小窗可以用說的對話（#63，ADR 0025）：按聲波的按鈕開始，說完自動送出、邊寫邊唸，唸完接著聽；按麥克風可以插話
- 小窗唸回覆可以換聲音（#63，ADR 0025）：`panel_speaker`（預設空的，用手機自己的），`"microsoft"` 有四種聲音可選，`"tts-local-cli"` 用這台電腦上的程式；要付費的服務一律不接
- 按下麥克風時，筆電先把聽寫程式準備好，不等說完才載入（#63）

### Fixed

- 記憶可以只說一部分名稱就刪掉，分不清是哪一條才問；太籠統的別的說法不收，內容更正後舊的值不再留著（ADR 0028，用真的 GPT 和 Claude 試出來的）
- doctor 不再每 5 分鐘查一次模型登入（#63）：查一次約 30 秒，會和聊天搶電腦。正常時 2 小時查一次（`[schedule] model_auth_every_min`），壞掉時照舊每輪查

## [0.6.0] - 2026-12-27

第一個有安裝檔的版本。Windows 下載 `AI-Workbench.exe`，Linux 下載 `install.sh`，步驟在 [docs/setup.md](https://github.com/EMUARU/ai-workbench/blob/main/docs/setup.md)。

- 用你自己的 ChatGPT 或 Claude 訂閱，在你自己的電腦上跑。設定頁目前只有繁體中文。
- 安裝檔沒有簽章，Windows 會警告「不明的發行者」。檔案的雜湊在 `SHA256SUMS`。
- 還沒在真機上驗過：重新開機後自動啟動、從頭登入 ChatGPT 或 Claude、手機、ARM。

### Added

- 小窗三種版面：泡泡、圓環、信紙，和 6 組配色隨意搭（#63）
- 小窗的私密對話（#63，ADR 0034）：另外一頁，PIN 或指紋進去，15 分鐘沒碰自動離開，每次是新的一段，以前的可以接著說或馬上刪；`panel_private`（預設 `"off"`）
- 私密對話可以在最後一次用過 30 天後自動刪掉，或馬上刪（#154，ADR 0008）：`[private] private_keep_days`（預設 0，不刪）、`secretary private list|expire|forget`；`scopes audit` 會說還沒設
- 小窗釘住的話不跟著每日備份上傳，因為是聊天原話而備份沒有加密（#63）；「外面的事」先列 5 件，其他按「還有 N 件」打開（#157）
- 外面的事直接在小窗的清單上（#157，ADR 0026）：GitHub、行程、重要的信由祕書檢查時寫下，不用等報告；`[checkin] reports = false` 拿掉晨報、晚間收尾、週回顧，改成早晚各最多響一次「有 N 件新的」，沒有新事就不響，不用模型。預設不變
- 小窗可以釘住聊天裡的一段話，或只複製那一段（#63，ADR 0027）
- 安裝的核心 `python -m ai_workbench.setup`（ADR 0033，`docs/setup.md`）：從空的電腦裝好 Node、OpenClaw、Claude Code、三個外掛、一般／私密、技能關卡、祕書、doctor、小窗和自動啟動，可以中斷、可以重跑；自己改過的設定留著。設定頁（`wizard`）在瀏覽器裡問問題、看進度、開官方登入。doctor 多一個 `gateway_restart_file`，用安裝程式裝的才有。
- 小窗可以打開總管做好的檔案（#63，ADR 0027）：聊天裡直接按，圖片直接顯示；放大鏡裡按專案列出所有檔案
- 小窗看得到總管記住了什麼（#63，ADR 0028）：按專案分開，可以換位置、回到上一次、刪掉再復原；私密的不列
- 小窗可以找以前聊過的（#63，ADR 0027）：右上角放大鏡，可以說時間（「上個月 民宿」），點了回到原位；還沒打字時列出決定過的事和最近聊的段落。用 OpenClaw 自己的全文索引，不呼叫模型。
- 讓別人也能裝的設計（ADR 0033，`docs/setup.md`）：盤點 24 個手動步驟、情境、證明。設定預設值不再寫死第一台筆電的磁碟和腳本（`doctor.toml` 沒寫 `disk_paths` 的話，現在只看家目錄所在的磁碟；要看別的磁碟請寫明）；doctor 可以不檢查 Tailscale（`check_tailscale`），修不好時可以指向安裝程式（`setup_app`）。
- 修正「重新登入 AI」登入 ChatGPT：有兩個以上代理時 OpenClaw 要求指定是哪一個，現在固定是共用的 `main`。
- 小窗點開一件事（#63，ADR 0027）：等你選的問題一次一題，選了會寫進那件事的紀錄；看得到每一步的時間、回答幾次、平均幾秒、用多少 token。新增 `secretary decide add --card <ID>` 和 `GET /api/card`。
- 外來技能要先整份讀過、登記，才裝得進去（`python -m ai_workbench.skills`，`docs/skills.md`）：接 OpenClaw 的 `security.installPolicy`，沒讀過或內容變了就擋下；doctor 會把繞過安裝放進來的、裝好後被改過的移到待讀區，不刪。要設定才會用。
- 技能關卡在 Windows 的做法：OpenClaw 在 Windows 不肯執行我們的檢查（`C:\` 預設權限），會全部擋下，所以讀過的技能改用 `python -m ai_workbench.skills install` 放進去；`policy` 不再需要家目錄的環境變數。
- 修兩個在 Windows 失敗的技能測試：掃描速度改成比「文字變 4 倍、時間變幾倍」，不再比秒數。
- 記憶每天加密備份（ADR 0031，預設關）：`[backup] memory_files`，一般和私密各一個檔，跟著每日備份上傳到私有 repo；`secretary memory-key` 做和確認鑰匙，`secretary backup --restore-memory` 在新電腦還原。
- 小窗的聊天分成「日常」和各個專案，每件事在同一段聊天裡有自己的名字（#63，ADR 0027，`panel_cards` 預設關）：送出前看得到「歸到：…」，按一下就能換或開成新的一件事；猜是哪件事在手機上算，不花額度；點名字看目前、下一步和已決定的事。專案也有自己的對話。打開後總管的規則多一段「每件事的紀錄和專案」。
- Each thing on the owner's list is a card with a short page (decided, where it stands, next, whose turn), and can belong to a project space: `secretary commit page|show|move`, `secretary space` (#63, ADR 0027). Behind the panel's chat a card can have a short OpenClaw conversation of its own that starts from its page (`panel_cards`, off; plugin `card-page`).
- 小窗的任務清單可以直接改（#63，ADR 0026）：完成、復原、延後、不做、加一件事、交給總管；分成「等你」「正在做」「之後」。改清單不花額度。
- 記憶改成一件事一行（ADR 0028，外掛 `plugins/facts`，要安裝才會用）：新的蓋掉舊的並留下日期和原話，主人親口說的才存得進去，可以換位置和復原，分一般、專案、私密。每則訊息只帶相關的幾條。虛構的 120 條事實、65 個問題：OpenClaw 內建搜尋找到 3 題，最好的情況 20 題；這個外掛在沒看過的題目上全部拿得到。說明見 `docs/facts.md`。
- 代理與技能的策略（ADR 0029）：從真實需要開始、用 4 件工作試過才留、四道關、一個代理最多看到 12 個技能、預設不開子代理。平台自己學到的技能先當草稿、試過才生效、改版要重跑舊案例（ADR 0030）。附證明與測試；`scripts/e2e_skill_gates.py` 重測 OpenClaw 自己的把關。
- 小窗可以傳檔案（#63，ADR 0025）：PDF、Word、表格等，一個最多 10 MB，一次共 18 MB；Android 也能從別的 App 分享檔案進來。斷線時留在手機，連上再送、只有一份。
- 小窗依主人實際使用的回饋整理（#63）：打開時輸入框不再縮成一條；清單裡的清單、沒有外框的表格、斜體顯示正確；換模型的系統訊息不再出現在對話裡；首頁拿掉問候和窗景，最上面改成有幾件事等你、正在做什麼。
- 小窗可以把回覆唸出來（#63，ADR 0025，預設不唸）：用手機自己的聲音，可以選「我用說的才唸」或「都唸」；程式碼、表格和網址不逐字唸，隨時可以停。
- 在小窗用說的（#63，ADR 0025，要開 `[panel] panel_voice`）：按一下說話，再按一下，文字放進輸入框，看過再送；也可以改成說完直接送出。聽寫由 OpenClaw 已經設好的那一種來做，小窗不另外接服務。沒聽懂或斷線時錄音還在，可以再試。
- 小窗可以傳照片、接收分享（#63，ADR 0025）：選照片、拍照、貼上，一次最多 4 張，先在手機縮小並去掉位置資訊；斷線時留在手機，連上再送、只有一份；總管正在回話時先等，因為排隊的照片模型看不到。Android 加到主畫面後，別的 App 可以把文字、連結、照片分享進來，放在輸入框等你送。
- 在小窗裡聊天（#63，ADR 0025，要開 `panel_chat`）：首頁和聊天最下面都能直接打字，回覆邊說邊出來；「等你決定」按一下就回答，4 秒內可以取消；斷線時話留在手機，連上自動送、每句只有一份；沒送到一定說原因。
- 小窗可以接上 OpenClaw 的對話（#63，ADR 0025，預設關）：這一步是伺服器端，收、送、停止都經過筆電，token 不到手機；同一句重送只算一次；聽不到其他對話，也不能設成私密對話。新設定 `[paths] openclaw_config`、`[panel] panel_chat`、`panel_chat_session`。新的檢查 `scripts/e2e_panel_chat.py`。
- 手機小窗（#63、#66，ADR 0024）：`python -m ai_workbench.panel` 在手機上看等你決定的事、額度、進行中的工作和答應的事。只看不改，要回答就複製一句話到聊天。6 組配色、亮暗、字級、區塊順序都能自己調；連不到筆電時顯示上次的樣子並說明。`--preview` 可以先看示範畫面。說明見 `docs/panel.md`。
- OpenClaw 讀不到 Claude 額度時，祕書改用 Claude Code 官方的 `/usage` 報告補上（#79），不啟動模型。廠商設定多了 `line` 和清單條件路徑，見 `docs/vendors.md`。
- 額度可讀性檢查（ADR 0022，#79）：`python -m ai_workbench.router.readability` 列出每家最近 3 天讀到幾次額度。兩家以上讀不穩時，平台不自己派雲端工作，只給建議；恢復後自動解除。`[dispatch] advisory` 與 `[readability]` 可調。讀額度的預設間隔從 60 改成 30 分鐘，補上原本約 9% 時間沒有可用讀數的空檔。設定檔自己寫了 `usage_refresh_min = 60` 的要改成 30 或刪掉那一行。帳本多一欄 `refresh`，第一次寫入時自動補上。
- Claude Code 收工檢查與更嚴的禁止清單（#71）：改了程式但 `ruff` 沒過或還沒完整跑過 `pytest`，Claude 會被退回，最多 3 次；`git reset --hard`、`git clean` 從「先詢問」改成直接禁止。說明見 `docs/agent-permissions.md`。改動只在 git 裡（暫存區或 commit）、資料夾裡還是舊版時也會被退回；`git clean` 的規則不再誤擋 `git cleanup` 這類名字。
- 受限的準備代理（ADR 0020，預設關）：`[prep] prep_agent` 指定一個只有 `web_search`、`web_fetch` 的 OpenClaw 代理來寫草稿。開始前檢查它的設定、做完核對它拿到的工具，草稿和決定由祕書程式寫。說明見 `docs/secretary.md`「受限的準備代理」。
- 通知的三個小修正（#58）：祕書背景程序正常結束時等送到一半的推播記下結果（最多 40 秒），不再開始新的；`state.json` 的 `carried`、`work_since` 格式不對時不再擋住工作完成的推播；剛好跨過午夜或安靜時段開始時，用拿到鎖之後的時間算次數；完成的工作照交付先後推播。
- 每日備份可以上傳（#58，預設關）：`[paths] data_repo` 加 `[backup] backup_push = true`，每天把設定、帳本、故障與祕書紀錄送到私有 repo 的 `laptop` 分支。說明見 `docs/secretary.md`「每日備份」。
- 每日備份（#58，預設關）：設 `[paths] backup_dir` 後，祕書每天備份工作紀錄、留 14 天，匯出成文字並當場驗證還原得回來。備份只留在這台電腦，不上傳。新指令 `secretary backup`。說明見 `docs/secretary.md`「每日備份」。
- 代理規則裡「交辦的工作要有證據」那段（`work add`／`verify`／`deliver`）改成一律寫入，不再要先打開 `[prep]`；「等老闆決定的事」仍只在打開時才有（#50、#58）。更新後要重跑 `secretary orders --write`。
- 祕書背景程序死掉會自動重啟（#58）：doctor 每 5 分鐘看它還在不在，不在就啟動，任何一小時內最多 3 次，起不來就通知主人。同時只會有一個在跑。要在 `doctor.toml` 的 `[paths]` 加 `secretary_config`（先更新程式再加，舊版會不認得）。
- 交辦的工作做好時推播一次（#50、#58）：`secretary work deliver` 之後手機收到「W1222-1 做好了，等你確認」，走同一個不漏不重複的流程，用每日急件的次數；次數用完或安靜時段先等著，等待中若回報已經列出它就不另外推。
- 通知不漏也不重複（#58）：祕書先存好代理的回覆，再推播，ntfy 接受了才記為已告知；程式中途被終止會補送，並先問 ntfy 有沒有收過，盡量不重複（少數情況仍可能重複一次）。新指令 `secretary reply`、`secretary outbox`，新設定 `reply_wait_min`。保證與限制見 `docs/proofs/outbox.md`。更新後要重跑 `secretary orders --write`，並重啟背景程序。
- 談心與查資料的驗收項目 `docs/acceptance/chat-and-research-quality.md` 與 ADR 0021：長期個性契合（從對話紀錄看更正次數與主動聊天次數的 4 週趨勢，不要求每次打分）、不漏掉能改變結論的證據；比較 Orca、Hermes、手機面板等窗口時，除了工程成果（主人付出的力氣算成本），也比談心、查資料，以及主人主動想打開哪個（被通知才開不算、追進度算成本），最後由主人決定留哪個。`ai_workbench.evals.bounds` 算「連續 n 次沒出錯」能證明的失敗率上限（有性質測試）。
- 評測題目格式加 `kind`（ADR 0021）：工程（預設；填寫完整的舊題目不用改，空白的 repo、commit、prompt 現在會報錯）、查資料（要附關鍵證據的網址、日期與查證日）、談心（固定對話，中途更正一次、之後至少 5 輪）。`for_answerer()` 只給作答模型看得到的部分；`python -m ai_workbench.evals <資料夾>` 檢查整個資料夾的題目。
- 談心 C2 的 4 週趨勢（ADR 0021）：`python -m ai_workbench.evals.trend <每週次數.csv>` 比較最近 4 週和前 4 週，主動聊天掉一半以上或更正率高 50% 以上就提醒。還沒有自動產生每週次數的腳本。
- 端到端驗收情境 `docs/acceptance/phone-handoff-e2e.md`：手機交辦 → 斷線、重啟 Gateway／Orca／祕書 → 團隊做完 → 手機收到可核對的成果；分兩段：先跑一次不注入故障的真實交付（看成果有沒有被採用、主人付出多少力氣，由紀錄整理），#58 修好、Orca 試用通過後再跑故障驗收；標出哪些步驟要主人在筆電前（#50）。
- `scripts/windows/pull-cloud-backup.ps1`（#64）：筆電每天把雲端試用主機的備份抓回來、核對雜湊、留 7 包；抓不到或雲端停止備份超過 3 天就推播。
- 換廠商不必改程式：`secretary.toml` 的 `[vendors.<id>]` 可以停用、啟用或新增一家，用量總表、額度讀取、登入檢查和桌面登入選單都照它。內建 Gemini，預設關閉。說明見 `docs/vendors.md`。
- AI 登入失效提醒：Claude 到期前每天推播一次；ChatGPT、Codex、Muse 連續 3 次檢查失敗就推播。桌面捷徑 `scripts/windows/ai-relogin.ps1` 可重新登入四種工具。說明見 `docs/usage.md`。
- 祕書每小時從官方 `muse usage --json` 讀 Muse 的 5 小時與每週額度（#65）。視窗還沒用過、讀數過舊或已過重設時間時記為不明，不當成 0%。
- 一月雲端主機試用的安裝腳本與操作手冊（#64、#81、ADR 0023）：貼一段文字就裝好 OpenClaw、祕書、Tailscale、健康檢查、每日備份與還原。雲端是另一個獨立窗口，不和筆電同步，只談非私密的事。CI 會在容器裡從頭裝一次。真的主機還沒開。說明見 `docs/cloud-trial.md`。
- 重審全部 ADR（`docs/meetings/2026-12-26-adr-review.md`）：對照筆電上實際在跑的東西更新 24 份，新增 ADR 0032（對主人只有一個總管，一家額度用完由另一家接）；GPT 額度不夠時可以由另一個 Claude 審查寫進流程；README、架構同步。
- 每輪聊天自動選模型（#88，預設關閉）：`router.hints` 在每次讀完額度後寫 `route-hints.json`，OpenClaw 外掛 `plugins/per-turn-router` 依它換這一輪的模型。讀數不明不換、主人在對話裡選過的模型不動、到停派門檻就不再自動選、選到的模型掛掉會退回原本的並冷卻 15 分鐘。`scripts/e2e_per_turn.py` 用真的 OpenClaw 加假模型測整條路徑。說明見 `docs/router-per-turn.md`。另外修正：帳本裡時間不對的讀數（例如在未來）不再被當成新鮮讀數，那個額度視窗會停止自動派到下一筆正常讀數為止，背景派工也適用；`router.toml` 可以是帶 BOM 的 UTF-8。
- `scripts/e2e_per_turn.py` 等測試 Gateway 的時間從 120 秒改成 300 秒，可用 `--start-wait` 調整；Gateway 中途停掉會馬上說，不再等到時間到（#88）。
- `docs/router-per-turn.md`（#88）：每輪對話經 OpenClaw `before_model_resolve` 走分派規則的研究。結論是自己寫薄外掛、讀 `router` 先寫好的檔案；證明不用過期讀數、延遲有上限（要設 hook 逾時，預設沒有）、出錯回到原模型、不進付費通道；列出筆電要確認的四件事。
- `docs/usage.md` 新增「OpenUsage 的讀法能不能搬」（#79）：Claude、ChatGPT 不搬，Muse 值得搬但要先在筆電確認 token；搬的時候金鑰不落地、缺的窗口記成不明；Claude 用量端點每小時約 30 次的讀取上限與設定下限。
- 祕書打擾次數寫成上限並加性質測試（`docs/secretary.md`「打擾的上限」）：一天最多 48 次、安靜時段只推非常緊急、沒確認的事每 120 分鐘才重推（一晚最多 5 次）。修正：同一件事重複出現時會推兩行並擠掉別的事，現在只佔一格。
- 「私密不會流到一般」寫成不變量並加性質測試（`tests/test_scopes_invariant.py`）。`scopes audit` 新增 `private-writes` 規則：私密代理的檔案工具能寫到自己工作區外（例如存進一般的 `MEMORY.md`）就報錯，之前只檢查一般讀私密這個方向。
- 祕書設定裡的相對路徑（包含沒寫的預設值）改從設定檔所在的資料夾算起，不再看指令在哪個資料夾執行（`gh`、`openclaw`、`self_command` 三個指令除外）；`C:data` 這種少了斜線的寫法會報錯；以前背景程序和指令可能各用各的工作紀錄（#50、#58）。原本靠相對路徑的人，要把舊檔案搬過去或改寫成絕對路徑。
- 守門 hook 用性質測試驗證：已知要擋的指令包進 13 種 shell 寫法仍會擋（`tests/test_guard_bypass.py`）。修正兩個繞過：`eval '…'` 沒拆開檢查；`python -m ai_workbench.router.lane --config r.toml on`（選項放在 `on` 前面）可以打開付費通道，hook 和權限規則都沒擋。
- 付費備用通道的月上限寫成不變量與定理（`docs/refusal-lane.md`「上限的證明」）並加性質測試。修正兩個會超過上限的漏洞：月中換通道服務名會重新算一份上限（現在加總所有通道服務）；負數金額會抵銷花費（現在當成已達上限）。
- 分派規則的上限寫成可驗證的性質（`docs/router.md`「可證明的上限」）：硬限制、保留額度、配速、審查換家、返工升級只改順序等 7 條，用 Hypothesis 隨機輸入測試；並證明平台自己吃掉的額度 < L + 一個任務。修正：帳號的 `stop_at_weekly_pct` 可以設超過 100，會讓平台吃掉主人的保留額度，現在報錯。開發依賴新增 `hypothesis`。
- ADR 0018：做 Orca 上面的「老闆層」，不重做 Orca；列出可量測的超越標準與 Orca 使用設定。
- 架構決策紀錄 0017：從零重訂 2027 策略，主打跨廠商、有證據的交付；三位獨立評審（含 GPT）的會議紀錄。
- 架構決策紀錄 0016：廠商個人代理（ChatGPT dots、Claude Duet、Gemini agent）是同儕，我們定位為跨廠商控制台；設計會議紀錄與 `docs/data-boundary.md`「廠商 app 不在邊界內」一節。
- 「祕書」改成「服侍團隊」：老闆只跟總管說話，總管負責把事做完；資源、專員、驗收、權限、維運是有固定代號與程式底線的職責；名字、溝通、主動程度、授權可自訂，主題只改名字。實作順序：主動準備 → 驗收把關 → 名字與主題。動工前的可行性證明（額度上界、核准／驗收／私密不變量、每天打斷上限）在 `docs/proofs/service-team.md`，由 `tests/test_service_team_design.py` 機器檢查。ADR 0020 與 `docs/service-team.md`，程式行為不變。
- 每天打擾上限（ADR 0020，`[checkin] max_interrupts_per_day`／`max_critical_per_day`，預設 3／2）：普通事項不再單獨推播，等晨報或晚間收尾；急件與「等不到下一則回報」的事各有每日次數，安靜時段只用緊急額度；被擋下的事留到下一則回報，不會漏。兩個都設 0 恢復舊行為。
- 驗收把關（ADR 0020 第二步、#59）：`secretary work`。交辦的工作要先寫好可執行的驗收條件，動工後不能改；`work verify` 自己跑全部條件，全過才是「通過」，沒過退回；狀態只能依序 new → running → executed → verified → delivered → accepted。做好的工作與退回 3 次的工作會進晨報。所有狀態變化由同一個規則函式在寫入與重讀時檢查；紀錄存在 SQLite，每次寫入是一個交易；驗收在建立時的資料夾執行，結果一筆寫入並綁定回報次數與登記，可選擇用產出檔的 SHA-256 綁定交付；紀錄對不上就停下等老闆看。
- 主動準備（ADR 0020 第一步，`[prep]`，預設關）：有期限的承諾在期限前最後一則晨報或晚間收尾之前「準備時間＋一次檢查間隔」開始準備（實際時區換算），固定工作（例如每週一、四用 `tw-job-scout` 找工作）照時間開始；只做草稿，結果是一個有選項和推薦的決定，放進晨報或晚間收尾，不另外推播；沒回報的準備會在晨報點名；多個程序同時寫也不會重複開工或弄丟紀錄。新指令 `secretary prep`、`secretary decide`。
- 服侍團隊的名字與主題：`secretary.toml` 新增 `[persona]`（主題 default／manor／office、從固定清單選怎麼稱呼老闆、自訂名字只用在推播與晨報標題），常設規則的身分只用主題職稱；不寫就和以前一樣，寫錯整段不套用；`secretary orders --check` 檢查已安裝的規則；`secretary jobs` 比對排程時間與時區、先建新的再刪舊的，移除失敗時收回新的，不會疊出重複或弄丟排程（ADR 0020）。
- 祕書背景程式可以在 Claude Code 登入到期前先換新，並等它寫完（`[quota] claude_login_renew`，預設關）。說明見 `docs/usage.md`。
- 架構決策紀錄 0007–0012：私密用雲端模型、對話不是記憶與記憶範圍、付費通道主人開關、強模型配速與保留、廠商是設定、自製介面與北極星指標；README 圖與 `docs/architecture.md` 同步。
- 以日本數位廳《AI 駆動開発実践ガイドブック》v1.0（2026-12-17）為流程依據：逐章對照表 `docs/dg-guidebook-mapping.md` 與 ADR 0015（#71）。
- 主人的常設規則（筆電上整理）：額度讀數超過 1 小時就視為過期、不自動派工；祕書記下月費（待核對）與每次任務的開始／結束；本月合計超過 `budget_notice_usd` 主動提醒一次；`router.guarded` 派工前先重新讀額度。說明見 `docs/owner-budget-controls.md`。
- 分派規則顧好強模型額度：帳號改成設定檔裡的 `[accounts.<id>]`（廠商不寫死，訂閱與 API 分開），強模型配速（`pace`）＋保留給主人（`reserve_pct`），API 帳號必須有月上限，非強模型返工率高的工作類型直接給強模型（`router.outcomes`）。主人直接要的事（`--direct`）與「這個重要，現在就做」（`--override`，記在 `overrides.csv`）不受平台自己的限制；被擋時列出一行一個的精簡選項。私密任務改為預設用雲端訂閱、不走付費通道（`private_local_only` 可改回只用本機）。模擬腳本 `scripts/simulate_router.py`。
- `AGENTS.md`（所有 AI 代理共用的指示正本，含停止規則與改動前必查的費用邏輯）與只引用它的 `CLAUDE.md`；測試檢查 200 行以內與必要段落（#71，指南 §2.1）。
- 「記憶是記憶，對話不是記憶」寫進一般／私密設計：對話紀錄不進記憶搜尋，`scopes audit` 新增 `transcripts` 規則，任一代理把對話紀錄索引進記憶就報錯。
- 工作方式 `docs/process.md`：主人是產品負責人（決定做什麼、先後、花費並驗收），模型團隊決定怎麼做；新增「使用者故事」issue 範本與 `story`／`po-decision`／`po-accept`／`needs-laptop`／P1–P3 標籤。
- 代理權限由工具強制：`.claude/settings.json`（拒絕讀密鑰、強制 push、開付費通道；合併 PR 要先問；關掉 bypass 模式；可用時開沙箱）、執行前檢查的 hook `.claude/hooks/guard_bash.py`（含測試）、`.codex/config.toml`（workspace-write、on-request、不開網路）、MCP 新增前 12 項檢查。說明見 `docs/agent-permissions.md`（#71，指南 §2.3.1–2.3.3）。
- 分清「你自己用」和「平台用」：`python -m ai_workbench.router.attribution`。付費 API 依平台專用 workspace／project 匯入官方帳單（精確）；ChatGPT 用 OpenAI 自己的分 App 數字（精確）；Claude、Muse 用平台活動紀錄估上下界。祕書背景程式自動記錄 OpenClaw 對話的活動，團隊模式的外部工作用 `attribution run` 包裝。用量總表多一段「誰用的」。說明見 `docs/attribution.md`。
- 付費備用通道開關 `python -m ai_workbench.router.lane on|off|status`：預設關，只有主人能開；第一次打開預設月上限 US$5、可用 `--cap` 改，到上限本月就停（只算平台的花費，主人自己的 `--personal` 不算）。只改設定檔那一節、保留註解；改完先驗證再原子替換，看不懂的寫法一律不動檔案。設定值可疑時（字串 "false"、訂閱模型當通道、無限大上限）一律視為關或已達上限。主人在對話裡說「打開／關掉付費通道」即可。
- CI 強化：第三方 Actions 改用 commit SHA 固定（有測試檢查）、測試量覆蓋率（下限 85%，目前 88%）、新增 `Supply chain` 工作流程：在 Ubuntu 與 Windows 上產生 CycloneDX SBOM，並用 `pip-audit` 掃描套件執行期依賴與 CI 工具的已知弱點，每個 PR 與每週跑一次（#71，指南 §2.3.6）。
- 私密與一般對話：`python -m ai_workbench.scopes`。用 OpenClaw 兩個代理分開記憶（一般看不到私密，私密看得到兩邊）；`render` 產生設定、`audit` 檢查六種洩漏路徑（含 OpenClaw 預設開著的跨代理讀對話紀錄）、`scan`／`move` 找出並搬走一般記憶裡看起來私密的句子；一般代理存記憶前先問。已在 OpenClaw 2026.12.8 實跑驗證關鍵字搜尋的隔離。說明見 `docs/private-general.md`。
- 開源與作品集整備：英文 README（中文移到 `README.zh-TW.md`）、`CODE_OF_CONDUCT.md`、`docs/adr/` 六份架構決策紀錄、`docs/data-boundary.md`（記憶與個資放哪裡、怎麼守住）、CONTRIBUTING 與 SECURITY 加英文摘要。
- 測試與審查規則 `docs/testing.md`：測試先行且期望值來自主人的驗收條件、四層測試金字塔對到現有測試、AI 產出程式的 9 項必查、常見假通過；PR 範本加上 AI 使用紀錄與改動規模（#71，指南 §2.2.7–2.2.8、§2.3.7、§2.4 B）。
- CI 個資檢查 `scripts/check_private_files.py`：OpenClaw 記憶與人設檔、帳本、日誌、狀態庫、Tailscale 機器網址、填了值的 ntfy 頻道一律不准進公開 repo（`git add -f` 也擋）。
- 團隊模式流程 skill `skills/team-mode/SKILL.md`：主控寫任務單、分派規則挑工程者、工程者在獨立 worktree 做、另一家模型審查（ACP 叫 Claude Code，或 codex-plugin-cc 的 `/codex:review`）、測試當裁判、最多退回兩次、主人合併。尚未在筆電上實跑（#4）。
- AI 使用紀錄 `docs/ai-usage-log.md`（以 PR 為單位、記哪些欄位、私密內容只放私有 repo）與 AI 相關事故處理 `docs/incident-response.md`（一人專案版的八個步驟、嚴重度、恢復前檢查）（#71，指南 §1.4.3–1.4.5、§2.4 C）。
- 拒答改派：`evals/refusal/prompts.toml`（15 題易被誤拒的合法題＋4 題有害對照）與 `python -m ai_workbench.evals.refusal` 量各模型拒答與說教率；`router --refused-by` 把被誤拒的合法要求改派給量出來最不會拒的訂閱模型，再來才是有月上限、預設關閉的備用通道；`router/legality.py` 是不轉派的底線。主管規則範本 `config/templates/manager-rules.md`。說明見 `docs/refusal-lane.md`。
- 跨家分派規則 `python -m ai_workbench.router <任務類型>`：依任務類型偏好順序與帳本最新讀數選 ChatGPT／Claude／Muse／本機；私密資料只給本機，週額度達 70% 或讀數不明、過期就不派，審查一定換一家，全部不能派時列出原因交給主人。說明見 `docs/router.md`。
- 花費帳本加 `scope` 欄：`personal`（老闆自己的用量，例如他自己用的 Claude API）照樣顯示但不算進平台總額；平台或代理用掉的照算。`usage spend … --personal`。
- 祕書規則新增「回應速度與品質」：每則訊息幾秒內回覆，超過約 30 秒的工作交給背景子代理、不在對話裡等，做完驗證再回報。
- `secretary usage`：整個服務的用量與花費總表（白話）。各家額度取帳本最新讀數（ChatGPT 由 `openclaw status --usage` 自動讀，`--refresh` 立刻讀，背景每小時讀一次；Claude、Muse 用截圖或用量卡手動記），本月花費對照常態預算 US$60 與上限 US$100，查不到的部分列出原因。`usage quota …`、`usage spend …` 記讀數與花費。OpenClaw 視窗被問「用了多少」時會照這張表回答。
- Windows 安裝檔（Inno Setup，只裝在自己的帳號，不用系統管理員，還沒簽章）。設定頁多了手機連線（帶著接 Tailscale，掃 QR code 打開小窗；別人設好的網址不動）、主動準備和 GitHub。準備代理在自己的 OpenClaw profile 裡也能檢查（ADR 0033）。
- 聽寫放進安裝：設定頁打開「用說的（聽寫）」，就裝好在這台電腦上跑的 Breeze-ASR-25，聲音不出電腦（`ai_workbench/voice/`）。下載斷線會從斷的地方接著下載。
- Linux 的 `install.sh`，沒有螢幕的雲端主機也能用（設定頁用 `ssh -L` 打開，沒人登入也會跑）。發版時會把 Windows 安裝檔、`install.sh` 和雜湊一起放上下載頁。
- 安裝檔裝的這一套可以和同一台電腦上的另一套並存：小窗的連接埠被用掉時自己換一個，開始功能表的「AI Workbench」會開對的那個，沒在跑時改開設定頁。

### Fixed

- `secretary jobs` 建立的三份報告在旁邊跑，只把結果貼進聊天（#157）：以前會塞進主對話。結果貼不進聊天時保留舊的排程。
- 小窗拒絕請求時先讀完內容再關連線（#63）：以前太早關，Windows 上對方偶爾收不到拒絕的原因，只看到連線中斷。
- 晚間收尾不再誤報「準備代理的設定不安全」：OpenClaw 會替它啟動的程式設 `OPENCLAW_STATE_DIR`，值就是平常的資料夾時不算換了設定檔；指到別處、換了家目錄或設定組仍然不開始準備。
- ADR 0020 狀態由 Proposed 改為 Accepted：決定與實作（#93、#95、#100–#102）主人已同意合併，表頭與 ADR 索引之前沒跟上。
- 自我修復不再多開一份 Gateway：登入後先等 Gateway 自己的開機啟動項（`boot_grace_s`），啟動前先確認沒有監督程式在跑，並改用 OpenClaw 的隱藏啟動檔（`gateway_launcher`）。之前開機時會多出第二份監督程式，每 33 秒跳出一個終端機視窗。
- 筆電實測找到的問題：`scopes render` 補上 `agents.defaults.systemAgent`（兩個代理時 OpenClaw 需要）並讓一般代理用關鍵字搜尋；`scopes scan`／`audit` 在日文或中文編碼的 Windows 不再因字元當掉；`audit` 讀不到設定時說出 OpenClaw 的原因，不再誤報「沒有代理」。文件補上：Claude Code 要新版、Gateway 執行中不能用 `--method cli` 登入、`memory index` 要在 Gateway 停止時跑；拒答評測寫上 ChatGPT 實測結果。
- 移除誤提交的執行狀態檔 `secretary-state/usage-refresh.txt`（#32 時測試寫進 repo），測試改在暫存資料夾執行，`.gitignore` 擋 `secretary-state/`、`doctor-state/` 與 OpenClaw 記憶檔。
- 用量總表會說出 OpenClaw 為什麼讀不到 Claude：Claude 只用 setup-token 登入時，OpenClaw 會把 Claude 整家略過、不報錯，祕書因此一天多沒拿到 Claude 讀數也沒察覺。現在每次自動讀取都列出沒回報的家與原因，Claude 讀數過期時附上手動補記的做法；原因與三種補法見 `docs/usage.md`。
- 窗口被問用量時不再跑 `usage --refresh` 等 3～4 分鐘（會卡住整個對話），直接用背景每小時讀到的總表回答。
- 背景自動讀 OpenClaw 額度的逾時從 5 分鐘放寬到 10 分鐘（筆電上要 3～4 分鐘，第一次就逾時）；結果記在 `usage-refresh.txt`，總表最後一行會顯示上次讀取是否成功。
- 晨報／晚間收尾的平台狀態只報每項檢查的最新狀態，不再把已恢復的故障和恢復通知並列（12/11 晚間收尾說「不能斷言全部修好」）。
- 剛裝好的小窗不再說「有些紀錄讀不到」，也看得到「記得的事」；在 Windows 用指令安裝時，時區照電腦的，不再是 UTC（都是在真的筆電上試裝時發現的）。

### Changed

- README（中英）改成產品首頁：主人的目標「盡可能主動幫我正確完成我的事」、給誰用、要解決的問題、三個承諾、成功指標、範圍界線、架構、路線圖與停止規則、已驗證與未驗證；ADR 0019 以產品定位、先服務單一使用者。
- 整理決策紀錄：ADR 0012 標為已取代，其他被修訂的 ADR 註明由誰修訂；ADR 索引加「從這裡讀起」與「已放棄的計畫」；舊架構與逐週計畫移到 `docs/archive/`，`docs/architecture.md` 改寫成現行三層架構。
- 縮小自建範圍：只自建跨家額度帳本與分派規則、評測題目、團隊模式流程；記憶、同一家內換模型、子代理、自動更新、提示注入隔離改用 OpenClaw 內建，評測執行改用 promptfoo。新規則：內建功能先實測才依賴，測不過就換。

### Removed

- 空的 `ai_workbench.memory` 套件（改用 OpenClaw 內建記憶）。

## [0.5.0] - 2026-12-11

### Added

- 祕書自己推播到手機（ntfy）：白天檢查有新事、晨報／晚間收尾／週回顧送出時，推一則短標題（幾件事、多急），點了打開 OpenClaw。內容不經過推播伺服器。原因：OpenClaw 2026.12.8 只推給已配對裝置，而用 Tailscale 登入的手機會跳過配對，所以只收得到測試推播。新指令 `secretary push "<標題>"`。
- `secretary jobs [--recreate]`：建立晨報、晚間收尾、週回顧三個 OpenClaw 排程。

### Fixed

- 安裝腳本仍會重複建立排程：比對改用 Python（容忍 CLI 輸出前後多的文字、Unicode 正規化），讀不到排程清單就不建立；已有重複的會刪到剩一個。

## [0.4.1] - 2026-12-11

### Fixed

- 自我修復預設不再自動執行 `openclaw doctor --fix`（它會先停 Gateway，在筆電上 20 分鐘跑不完，造成手機斷線），重啟無效時改為通知主人；指令逾時時整組程序一起結束（以前只結束 cmd.exe，底下的 node 還在跑）。
- `install-secretary.ps1` 在 PowerShell 5.1 讀 openclaw 輸出時把中文排程名稱讀壞，導致重複建立排程、沒刪掉舊排程：改用 UTF-8 讀取並以 JSON 的 `name` 比對。

## [0.4.0] - 2026-12-11

### Changed

- 祕書的白天檢查改成在 OpenClaw 外面背景執行（`secretary watch`，登入時自動啟動），有新事才用 `openclaw system event` 叫代理。舊做法用 automations 觸發腳本，在 OpenClaw 2026.12.8 每次評估都讓 Gateway 卡住約 3 分鐘、手機一直重新連線。安裝腳本會移除舊的「祕書：白天檢查」排程。

## [0.3.2] - 2026-12-11

### Fixed

- 誤報「OpenClaw 指令無法執行」：`openclaw models status` 平常就要約 30 秒，同時有其他指令在跑時超過舊的 60 秒上限。上限改成可設定的 `cli_timeout_s`（預設 150 秒），逾時只記錄為「變慢」；只有找不到指令才通知主人。
- 祕書試跑發現的兩個問題：代理在「發送後」才 ack 做不到（最終回覆就是發送），改成回覆前先 ack；觸發腳本在 PowerShell 執行加了引號的路徑會報錯，改成不加引號（路徑不得有空格）。

## [0.3.1] - 2026-12-11

### Fixed

- 背景執行的 doctor／祕書每次呼叫 `openclaw.cmd` 都會跳出空白黑視窗：子程序改用 `CREATE_NO_WINDOW`（只在 Windows）。

## [0.3.0] - 2026-12-11

### Added

- 主動祕書 `ai_workbench.secretary`：晨報、白天檢查、晚間收尾、週回顧；來源有 GitHub、承諾清單、額度帳本、平台事件，以及可選的 Gmail／行事曆（gog）。白天檢查由觸發腳本先比對，沒有新事就不跑模型；同一件事只說一次，送達確認後才記為已告知；安靜時段只推最緊急的。承諾清單 `secretary commit`、預先授權規則寫進 `AGENTS.md`、Windows 安裝腳本（#21）。

## [0.2.2] - 2026-12-11

### Fixed

- 模型登入檢查誤判：改讀 `models status --json`，只有登入資料真的失效才請主人重新登入；Codex 執行路線不可用（但登入正常）只記錄、不通知。
- 通知沒送到 OpenClaw 主對話：`openclaw.cmd` 會在換行處截斷參數，導致 `--mode now` 遺失；訊息改成一行、旗標放在 `--text` 前面，並可用 `notify_session_key` 指定對話。

## [0.2.1] - 2026-12-11

### Fixed

- Windows PowerShell 5.1 執行 `install-doctor.ps1` 時中文亂碼導致解析錯誤：`.ps1` 改存 UTF-8 with BOM，CI 新增編碼檢查（`scripts/check_ps1_encoding.py`）。

## [0.2.0] - 2026-12-11

### Added

- 自我修復 `ai_workbench.doctor`：每 5 分鐘檢查 Gateway（存活、就緒、回應時間）、Tailscale、模型登入、`gh`、磁碟；分級處理（重啟 → 已知修法 → 通知主人唯一一步）；每小時重啟上限；事件紀錄寫入私有資料 repo；Windows 安裝腳本（#15）。

## [0.1.0] - 2026-12-10

### Added

- 專案骨架：README、MIT 授權、`.gitignore`、開發流程（CONTRIBUTING）、PR 與 issue 範本。
- GitHub Actions CI：lint、單元測試、gitleaks 密鑰掃描、skill 安全掃描。
- 三個自建元件的骨架：路由與額度帳本、分層記憶、評測集執行器。
- `skills/registry.md` 與 skill 範本、`plugins/` 與設定範本。
- 合併到 main 後自動打版本號並建立 Release（`.github/workflows/release.yml`）。
