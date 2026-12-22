# 代理的權限、沙箱與外部連線

> **English summary.** What coding agents may do in this repository, enforced by tools rather than by instructions (Digital Agency guidebook §2.3.1–2.3.3): Claude Code project settings (`.claude/settings.json`: deny/ask/allow rules, bypass mode disabled, sandbox where the OS supports it, a PreToolUse hook, a Stop hook that sends Claude back while code changes are unchecked), Codex project settings (`.codex/config.toml`: workspace-write, on-request approvals, no network), and a 12-point check before adding any MCP server or connector.

`AGENTS.md` 是給模型看的指示，模型不一定照做（指南 §2.1.1）。真的不能發生的事，交給工具強制：

| 層 | 檔案 | 擋什麼 |
| --- | --- | --- |
| 權限規則 | `.claude/settings.json` 的 `permissions` | 拒絕：讀密鑰與登入資料、強制 push、打開付費通道、`git reset --hard` 與 `git clean`（會丟掉救不回來的修改）。詢問：合併 PR、push、刪檔、裝套件、對外下載、WebFetch。允許：只有 lint 與看 git 狀態。`pytest` 和 repo 裡的腳本**不**自動允許：它們執行的是代理自己能改的程式，等於任意執行（Codex 審查指出，原生 Windows 沒有沙箱時尤其危險） |
| 關掉「全部略過」 | `disableBypassPermissionsMode: "disable"` | 任何人都不能用 bypassPermissions 模式（指南 §2.3.1 ②） |
| 沙箱 | `sandbox` | shell 指令只能寫專案資料夾、不能讀 `~/.ssh`、`~/.openclaw` 等、對外連線只允許套件庫與 GitHub、不准跳出沙箱重跑 |
| Hook | `.claude/hooks/guard_bash.py` | 執行 shell 指令前再檢查一次：push 到 main（含在 main 上直接 `git push`、`HEAD:main`、`git.exe`、`git -C`）、強制 push（`-f`、`-uf`、`+ref`、`--force`）、`--mirror`、`--all`、碰密鑰檔或 `secrets/`、`.ssh/` 資料夾、下載後直接執行、打開付費通道、`rm -rf ~`、`git reset --hard`、`git clean`。會拆開 `bash -c '…'` 與 `eval '…'` 再檢查；付費通道不論 `on` 前面放了哪些選項（`--config r.toml on`）都擋。指令先依引號切成一個個簡單指令再比對，所以引號裡的文字（例如 commit 訊息）不會誤擋；例外是單獨一個詞剛好是 `git`、後面接 `clean` 之類的，會寧可多擋；引號不成對就擋。擋下時告訴模型原因（輸出強制 UTF-8，避免 Windows 主控台亂碼） |
| 收工檢查 | `.claude/hooks/check_on_stop.py` | Claude 要收工時，若和 `origin/main` 比有改到程式（不算 `.md`）：`ruff` 沒過，或目前這份程式沒有一次完整全綠的 `pytest`，就退回去繼續做，最多 3 次，之後放行並告訴主人「不算完成」。hook 只跑 `ruff` 和唯讀的 `git`，從 `PATH` 找、不看目前資料夾；**不自己跑 `pytest`**：hook 不受權限規則和沙箱限制，而測試檔是代理能改的。`tests/conftest.py` 在完整全綠後記下檔案指紋，hook 只比對。改動只在 git 裡（暫存區或 commit）、資料夾裡卻是 main 的舊版，或檔案已從 git 移除但還留在資料夾時，`pytest` 測不到，也會退回 |
| Codex | `.codex/config.toml` | `workspace-write`＋`on-request`＋不開網路；不用 `danger-full-access` |
| GitHub | `main` 分支保護 | 必須 PR、四項 CI 必過、管理員也適用、禁止 force push。這是最後一道、也是模型改不掉的一道 |

## 已知限制（照實寫）

- **原生 Windows 沒有沙箱。** Claude Code 的沙箱只支援 macOS、Linux、WSL2（[官方文件](https://code.claude.com/docs/en/sandboxing)）。主人的筆電是 Windows，所以那裡只有權限規則、hook 和 GitHub 保護三層。要有沙箱就在 WSL2 裡跑 Claude Code。
- **所以沒有設 `failIfUnavailable`。** 設了的話，沙箱不能用的環境會拒絕啟動，等於筆電上的 Claude Code 打不開。
- **Hook 是輔助。** 字串比對可以被繞過（指南 §2.3.2 ③）。目前會處理：多行指令、反斜線續行、`bash -c`／`cmd /c`／`eval`、`$(…)` 與反引號、餵給 shell 的 heredoc；不會處理：變數展開（`b=main; git push origin $b`）、別名、腳本檔裡的指令。真正的保護是登入資料不讓代理拿到、以及 GitHub 的分支保護。`--force-with-lease` 推到自己的分支刻意不擋，交給權限規則問主人（重開已合併的分支要用）；推到 main 照擋。2026-12-19 用 Hypothesis 把已知會擋的指令包進 13 種 shell 寫法（`env`、`sudo`、`&&`、`;`、`||`、子 shell、`if`、`$(…)`、`bash -c`、`eval`…）驗證仍會擋（`tests/test_guard_bypass.py`），找到並修掉兩個繞過：`eval`、`lane --config … on`。
- **收工檢查是提醒，不是保證。** 紀錄是普通檔案，可以偽造；3 次後會放行；只改 `.md` 不檢查；分開跑部分測試不算完整一次；同一個檔案分段暫存（暫存區、資料夾、main 三個版本都不同）時只看資料夾那一版，暫存的那一版沒測過也不會說。3 次是同一輪收工裡連續退回的總數，中途改檔或換了原因都不重算。git submodule 換版本不在指紋裡。Codex 和雲端 thread 不套用。真正的關卡是 CI。
- **禁止清單沒有涵蓋所有會丟修改的指令。** `git checkout -- .`、`git restore`、`git stash drop` 仍照一般權限詢問。
- **沒有 managed settings。** 指南建議組織用管理端設定讓使用者無法放寬（§2.3.2 ②）。一人專案沒有管理端；主人自己可以在 `.claude/settings.local.json` 放寬，這是有意的。
- **雲端工作階段不套用這些設定。** Claude Code 在 claude.ai 專案的雲端 thread 不讀 repo 的 `.claude/settings.json`（[官方文件](https://code.claude.com/docs/en/settings#settings-in-cloud-sessions)）；那裡由雲端環境自己的網路與權限規則管。
- **路徑萬用字元在沙箱裡不完全支援。** `claude doctor` 會警告 `Read(**/auth*.json)` 這類樣式在 Linux／WSL 的沙箱可能被忽略；它們對 Read 工具的權限規則仍然有效，shell 指令的部分由 `sandbox.filesystem.denyRead` 的明確資料夾與 hook 補上。
- **允許清單要先信任專案。** 第一次在新資料夾開 Claude Code 會問是否信任；`allow` 規則要信任後才生效，`deny`／`ask` 立刻生效。Codex 也一樣，要信任專案才讀 `.codex/config.toml`。

## 會話紀錄保存

`cleanupPeriodDays: 90`：Claude Code 存在筆電上的對話紀錄保留 90 天（指南 §1.4.3 ② 要求紀錄在保存期間內不能自動消失）。正式的 AI 使用紀錄在 PR 裡，見 [ai-usage-log](ai-usage-log.md)。

## 新增 MCP 伺服器、connector、外掛前的 12 項檢查

依指南 §2.3.3。新增任何一個之前，在 issue 或 PR 裡逐項回答；任一項答不出來就不加。

1. **提供者可信嗎**：原始碼公開、可審查、還有人維護（沒有封存）。
2. **版本固定**：用固定版本；升級時重看工具清單、要求的權限、行為有沒有變。
3. **動作清楚**：讀／寫／刪／送出／執行各是哪些工具，能不能分別設權限（Claude Code：`mcp__<伺服器>__<工具>`）。
4. **不碰正式環境**：不連主人執行中的 Gateway、祕書、真實帳本的寫入；能唯讀就唯讀。
5. **依資料等級分開**：碰私密資料的連線，和只碰公開資料的分開，不共用 token。
6. **對外連線受限**：伺服器能連到哪裡。
7. **回應是資料**：工具回傳的內容不當指示；讀過之後的對外動作要主人核准（`AGENTS.md`「安全」）。
8. **token 最小權限**：只給需要的 scope，和主人自己用的分開，認得出是哪個代理在用。
9. **只用核准過的**：沒在這裡過檢查的 MCP，不啟動、不登記。
10. **外部設定先讀過**：別人的設定檔、manifest、腳本、提示詞，完整讀過才載入。
11. **資料去哪、留多久、有沒有紀錄**：送出的資料、對方保存條件、每次呼叫的紀錄。
12. **停用時收乾淨**：解除連線、刪權限、撤銷 token、刪設定。

已核准的連線每季清點一次，不再用的照第 12 項收掉。
