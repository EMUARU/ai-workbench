# 雲端主機試用（2027-01，一個月）

一台在新加坡的小主機，筆電關著也醒著：聊天、查資料、記承諾、交辦工作、早晚報。設計理由見 [ADR 0023](adr/0023-cloud-trial-is-a-second-window.md)，issue #64、#81。

## 先知道這幾件事

- 它是**另一個窗口**，不是筆電的分身。交給它的事留在它那裡，兩邊互不讀寫，所以不會有兩邊搶做同一件事。手機推播的名字是「雲端總管」。同一件事不要兩邊都交辦，這個程式擋不住。
- **只談非私密的事。** 那裡沒有 GitHub、信箱、行事曆的登入，也沒有筆電的記憶。你打字進去的內容只靠一條規則提醒代理轉回筆電，不是程式擋住。
- **費用**：US$12／月（1 核、2 GB、50 GB）加每週備份 20% ＝ **US$14.40／月**，按秒計，封頂 28 天。DigitalOcean 的稅務頁沒有列台灣，實際以第一張帳單為準。**關機照樣收費，要刪除才停**。
- 用的是同一個 ChatGPT 帳號的額度；額度由筆電讀，筆電關著時沒有人提醒 80%。

## 主人要做的事（約 20 分鐘，一次）

1. **Tailscale 加一條規則**（[Access controls](https://login.tailscale.com/admin/acls/file)）。讓你的裝置連得到雲端，雲端連不到你的裝置：
   - 加一段 `"tagOwners": {"tag:aiw-cloud": ["autogroup:admin"]},`
   - `grants` 裡原本的 `"src": ["*"]` 改成 `"src": ["autogroup:member"]`（舊格式是 `acls`，一樣只改 `src`）
2. **手機 ntfy App 訂閱新頻道**。頻道名稱在 Claude 給你的那段文字裡（`NTFY_TOPIC=` 後面）。
3. **[註冊 DigitalOcean](https://cloud.digitalocean.com/registrations/new) 並放信用卡**，然後按 Create → Droplets：

   | 欄位 | 選什麼 |
   | --- | --- |
   | Region | Singapore |
   | Image | Ubuntu 24.04 (LTS) x64 |
   | Size | Basic → Regular → US$12／月（2 GB／1 CPU） |
   | Backups | 打開，Weekly |
   | Authentication | SSH Key → 貼上 Claude 給你的公鑰 |
   | Advanced options → Add Initialization scripts | 貼上 Claude 給你的整段文字 |
   | Hostname | `aiw-cloud` |

4. **等手機響**（約 5 分鐘）：「雲端主機等你核准」，點開、登入、按 Connect。
5. **再響一次**：「雲端主機好了」，點開網頁 → Settings → Models → Connect provider → OpenAI，照畫面登入 ChatGPT。
6. 在 DigitalOcean 的 Billing 設 **US$20 的帳單提醒**。它只提醒，不會停機。

做完跟 Claude 說「雲端好了」，後面由團隊做。15 分鐘沒響也跟 Claude 說。

## 團隊要做的事

準備（主人動手前）：

```bash
python deploy/cloud/render.py --ref <main 上審過的完整 commit> > user-data.yaml   # 含推播頻道，不進公開 repo
ssh-keygen -t ed25519 -f ~/.ssh/aiw_cloud                                           # 在筆電，密碼留空，公鑰給主人
```

筆電的 `~/.ssh/config` 加這段，之後的 `ssh`、`scp` 和自動抓備份才會用這把金鑰：

```text
Host aiw-cloud
  IdentityFile ~/.ssh/aiw_cloud
  IdentitiesOnly yes
```

主機好了之後，從筆電：

1. `ssh root@aiw-cloud` 連得到；公開 IP 的 22 埠連不到。
2. 在雲端 `curl -m 5 http://<筆電的 Tailscale IP>:18789/` 和筆電的 `https://…ts.net/` 都要**連不到**。連得到就是第 1 步的規則沒生效，先停下來修。
3. `openclaw security audit` 沒有嚴重問題；`free -m` 記一次閒置、一次聊天中的記憶體。
4. 先做第一包備份：`ssh aiw@aiw-cloud /opt/ai-workbench/deploy/cloud/backup.sh`。再讓筆電每天抓：`scripts\windows\pull-cloud-backup.ps1 -Install`，看到「已有最新的備份」。
5. 筆電關機，手機問一件事、交辦一件事，再打開筆電，確認兩邊的 `secretary work list` 沒有重複。

## 平常

| 情況 | 會發生什麼 |
| --- | --- |
| Gateway 或祕書死掉 | systemd 幾秒到 30 秒內重啟 |
| Gateway 活著但卡住 | 每 5 分鐘檢查，連續 2 次就重啟；連續 4 次（最久約 20 分鐘）推播 |
| 磁碟剩不到 3 GB、備份失敗 | 推播 |
| 系統安全更新 | 自動裝，需要重開機就在 04:30 |
| 整台主機不見 | 主機自己說不了。筆電超過 3 天抓不到備份才推播；早晚報沒來是最早的跡象 |

備份每天 03:30 做一包（對話、記憶、設定、登入、承諾與工作），當場驗證，主機留 3 包、筆電留 7 包，另外 DigitalOcean 每週一份整台的。**裡面有登入資料**，只放主機和筆電，不進任何 repo。

## 還原

同一台，或用**同一段文字**重開一台新的（推播頻道才會一樣；**不要讓兩台用同一份備份同時跑**）。重開新的之前，在 DigitalOcean 刪掉舊主機、在 Tailscale 後台刪掉舊的 `aiw-cloud`（不然新的會拿到別的名字），筆電跑 `ssh-keygen -R aiw-cloud`。然後：

```bash
scp -r <筆電上的 aiw-日期-時間> aiw@aiw-cloud:
ssh root@aiw-cloud /opt/ai-workbench/deploy/cloud/restore.sh /home/aiw/<aiw-日期-時間>
```

備份有缺或對不上，什麼都不會改；換到一半失敗，會換回原本的資料。換掉的內容留在 `/home/aiw/before-restore-*`，確認沒問題再刪。

**還原後先核對再繼續。** 備份之後做的事，還原後的紀錄裡沒有，可能會被再做一次。`restore.sh` 最後會列出兩邊不一樣的工作和承諾，團隊逐項處理：已經做完的標成做完，沒做的重新交辦，已經寄出或發布的不要重做。舊主機已經不在時沒有清單可看，就對照手機推播和聊天，從備份那天看起。

## 退回筆電、結束試用

筆電從頭到尾沒有變動，所以退回就是不再用雲端：

1. 請雲端列出還沒完成的承諾和工作，要留的在筆電重新交辦。
2. 筆電跑一次 `pull-cloud-backup.ps1`。舊工作紀錄要看時，`secretary backup --restore <data 裡的 work-export.jsonl> <新檔名>`。
3. 雲端登出 ChatGPT（Settings → Models），Tailscale 後台刪掉 `aiw-cloud`。
4. 主人在 DigitalOcean 按 **Destroy**，連同備份。停用排程：`Unregister-ScheduledTask 'AI Workbench Cloud Backup'`。
5. 筆電上的雲端備份保留 30 天後刪除。

**停損**：一個月到、帳單要超過 US$22、出現一次私密內容外流、或 ChatGPT 因為機房登入被限制，就停下來問主人。

## 一個月後看什麼

早晚報準時的天數、主機自己重啟幾次、記憶體最高多少、含稅花了多少、主人主動打開它幾次（ADR 0021）、登入有沒有掉。

## 驗證了什麼

在乾淨的 Ubuntu 24.04 容器（systemd、1 核、2 GB）用真的 OpenClaw 2026.12.10 從頭裝，`scripts/e2e_cloud_host.sh` 逐項檢查，CI 在這些檔案有改動時會重跑。Tailscale 和 ntfy 在這裡是假的。

- **安裝**：約 100 秒。核准前外面連不到 Gateway；核准後公開的 SSH 關閉，Gateway 只聽本機。
- **故障**：Gateway 和祕書被強制終止會自己回來；一直起不來只推播一次，恢復時再推一次；重跑安裝不會重複通知。
- **備份與還原**：壞掉的備份會被拒絕；還原後對話設定、筆記、承諾、工作、三個排程都在。Codex 外掛不在備份裡，還原後約 3 分鐘內自己重裝。
- **記憶體**（一次量測）：閒置時所有程式合計 1.26 GB，裝了 Codex 外掛是 1.43 GB。2 GB 主機加 2 GB swap 放得下，但不寬裕。

**還沒驗證**（等主機開了才能做）：真的 DigitalOcean 與 cloud-init、真的 Tailscale 登入與規則、手機收到推播、從機房 IP 登入 ChatGPT、實際對話時的記憶體。對話時若記憶體不夠，下一級是 4 GB，含備份 US$28.80／月，超過核准的 US$22，要先問主人。筆電的備份抓取程式在 PowerShell 5.1 用假的連線測過，還沒連過真的主機。

來源（2026-12-22 查）：[DigitalOcean 價格](https://www.digitalocean.com/pricing/droplets)、[計費方式](https://docs.digitalocean.com/products/droplets/details/pricing/)、[備份價格](https://docs.digitalocean.com/products/backups/details/pricing/)、[稅](https://docs.digitalocean.com/platform/billing/taxes/)；OpenClaw 2026.12.10 內附文件 `install/digitalocean.md`、`vps.md`、`gateway/tailscale.md`、`install/backups.md`。
