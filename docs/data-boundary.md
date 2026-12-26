# Data boundary · 資料界線

This repository is public. It holds **code, templates and docs only**. Everything personal stays on the owner's laptop or in a separate **private** repository (`ai-workbench-data`).

本 repo 公開，只放程式、設定範本與文件。個人的東西只放在筆電或私有 repo `ai-workbench-data`。

| What · 什麼 | Where · 放哪裡 | Why · 為什麼 |
| --- | --- | --- |
| OpenClaw memory: `USER.md`, `MEMORY.md`, `SOUL.md`, `IDENTITY.md`, `DREAMS.md`, daily notes in `memory/`, `facts/facts.md` · OpenClaw 記憶與人設檔 | Laptop (OpenClaw workspace); facts: encrypted daily backup to the private repo (ADR 0031) · 筆電；事實每天加密備份到私有 repo | Preferences, life context and conversation summaries · 偏好、生活脈絡、對話摘要 |
| Quota and spend ledgers, handoffs, chat ratings · 額度與花費帳本、交接、談心評分 | Private repo `ledger/`, `journal/` | Usage habits and money · 使用習慣與花費 |
| Real settings (`secretary.toml`, `doctor.toml`, `router.toml`, budget) · 真正的設定 | Private repo `config/` | Contain the phone-push topic and machine address, which work like passwords · 內含推播頻道與機器網址，等同密碼 |
| Incident log, secretary commitments · 故障紀錄、祕書承諾清單 | Private repo `incidents/`, `secretary/` | Personal schedule and errands · 個人行程與待辦 |
| Eval tasks (from the owner's own projects) · 評測題目 | Private repo `eval/` | Based on private code · 取自私人專案 |
| Sign-ins, tokens, OpenClaw state database and backups · 登入、token、OpenClaw 狀態庫與備份 | Laptop only, never in any repo · 只在筆電，任何 repo 都不放 | Full account access · 等同帳號本身 |
| Cloud trial host (January 2027): its own chats, commitments, sign-ins and backups · 雲端試用主機自己的對話、承諾、登入與備份 | That host, the provider's weekly image, and the laptop. Never in any repo. Non-private topics only (ADR 0023) · 那台主機、主機商的每週備份、筆電；任何 repo 都不放，只談非私密的事 | It contains account sign-ins · 內含登入資料 |
| Runtime state (`secretary-state/`, `doctor-state/`) · 執行狀態 | Laptop only · 只在筆電 | Machine-specific, changes every minute · 每分鐘在變 |

## How it is enforced · 怎麼守住

1. `.gitignore` blocks the files above, including OpenClaw memory file names anywhere in the tree.
2. CI runs `scripts/check_private_files.py` on every pull request: it fails on those paths even if someone uses `git add -f`, and on contents that look like a Tailscale machine address or a filled-in ntfy topic.
3. CI runs gitleaks for tokens and keys.
4. Tests run in a temporary folder (`tests/conftest.py`), so default relative state folders can no longer be created inside the repo. This closed a real leak: a runtime status file had been committed in PR #32 and is removed here.

## Memory specifically · 關於記憶

What the owner wants remembered is kept in one Markdown file per scope, `facts/facts.md` in the OpenClaw workspace on the laptop. The plugin in `plugins/facts/` reads and writes it ([facts.md](facts.md), ADR 0028). A message to a cloud model takes along the few facts that fit it, and the names of the others. This repo holds the plugin and made-up test facts (`evals/facts/`), never a real one.

主人要記住的事放在筆電 OpenClaw 工作區的 `facts/facts.md`，一般和私密各一份，由 `plugins/facts/` 讀寫（[facts.md](facts.md)、ADR 0028）。傳給雲端模型的訊息會帶上相關的幾條，和其他事實的名稱。本 repo 只有外掛和虛構的測試題（`evals/facts/`），不放真的記憶。每天可以加密備份到私有 repo，鑰匙只在筆電和主人的密碼管理器（ADR 0031，[secretary.md](secretary.md)）。

## Vendor apps are outside the boundary · 廠商 app 不在邊界內

What the owner says in the vendors' own apps (ChatGPT, Claude, Gemini, Muse) and what their personal agents (ChatGPT dots, Claude Duet, Gemini agent) read through connectors goes into that vendor's memory and is not covered by our private mode (ADR 0016). Private matters go through our private agent only, and accounts used for private matters are not connected to vendor agents. Whether OpenClaw's ChatGPT-login calls also reach ChatGPT memory is not yet verified (laptop check).

在廠商官方 app 裡說的話、廠商代理透過連接器讀到的資料，會進該廠商的記憶，不受我們私密模式保護。私密內容只走我們的 private agent；私密用途的帳號不要接到廠商代理。
