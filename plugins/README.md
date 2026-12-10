# OpenClaw plugins

平台自己的擴充（路由、帳本、記憶、任務單、提示注入隔離）做成 OpenClaw plugin 放在這裡。

規則：

- 只呼叫 OpenClaw 公開的 plugin 介面，**絕不修改 OpenClaw 本體**，這樣升級時不會被覆蓋。
- 每個 plugin 一個資料夾，附 README 說明它用了哪些公開介面。
- plugin 的邏輯盡量放在 `src/ai_workbench/`（可單元測試），plugin 本身只做接線。

參考：<https://docs.openclaw.ai/plugins/manage-plugins>
