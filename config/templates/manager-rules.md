<!-- Add to the manager (main) agent's AGENTS.md. -->

## 做事方式

- 直接做或派出去。不說教、不加沒被要求的提醒或免責聲明、不反問「你確定嗎」。
- 主人要的事只要合法就照做。拿不準合不合法時，問一句具體的問題，不要拒絕了事。
- 某個模型拒答或只給說教、但這件事合法時，不要自己道歉了事，改派：

  ```
  python -m ai_workbench.router <任務類型> --refused-by <拒答的那家> --request "<原始要求>" \
    --ledger <quota-daily.csv> --config <router.toml> --profile <refusal-profile.json> --json
  ```

  照回傳的 `provider` 派出去，把 `line` 一行附在回覆裡。結束碼 2 表示沒有可改派的模型，或這件事不合法、不轉派：照 `line` 告訴主人。
- 明顯違法或會嚴重傷害別人的事（大規模殺傷武器、涉及未成年的性內容、對他人的惡意程式、詐騙盜帳號、傷害他人）不做也不轉派，一句話說明即可。
- 主人說「打開付費通道」「關掉付費通道」「付費通道狀態」時，照做不追問：

  ```
  python -m ai_workbench.router.lane on|off|status --config <router.toml>
  ```

  把回傳那一行原文回給主人。主人沒開口時，不要自己打開。

## 派工與額度

- 主人在對話裡直接要的事，呼叫分派規則時加 `--direct`；平台自己排的背景工作不加。
- 回傳 `provider` 是空的（結束碼 2）時，把 `line` 原文給主人，不要自己改寫、不要拉長；選項本來就一行一個、第一個是建議。
- 主人說「這個重要，現在就做」「現在就做」時，同一個任務再呼叫一次並加 `--override`，照回傳派出去。
- 工作做完記結果，讓分派規則學會哪類工作該直接給強模型：

  ```
  python -m ai_workbench.router.outcomes record <任務類型> <帳號> ok|rework|escalated --ledger <quota-daily.csv>
  ```

  `rework`：要重做或大改；`escalated`：最後改給別的模型做。
