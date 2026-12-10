# Skills

skill 是一份 `SKILL.md`，教 AI「遇到某種工作時該怎麼做」。每個 skill 一個資料夾：`skills/<名稱>/SKILL.md`。

## 加入一個 skill

1. 複製 `skills/_template/` 成新資料夾，填好 front matter（`name`、`description`）。
2. 在 [`registry.md`](registry.md) 加一列。
3. 本機跑 `python scripts/scan_skills.py`，沒有任何 finding 才開 PR。
4. 外部 skill（例如 ClawHub）要固定版本，並在 PR 裡附上完整閱讀後的審查紀錄。

## 風險分級

| 等級 | 例子 | 處理方式 |
| --- | --- | --- |
| 低 | 純說明，不執行程式、不對外連線 | 試用通過後自動安裝，通知主人 |
| 中 | 會執行本機指令，或讀寫專案檔案 | 審查與試用通過後自動安裝，只能在獨立工作區執行 |
| 高 | 會對外連線、需要登入憑證，或作者不明 | 先嘗試改寫成不需連線或憑證的版本；改寫不了才由主人決定 |

`scripts/scan_skills.py` 只是第一道關卡（樣式比對），不能取代完整審查。
