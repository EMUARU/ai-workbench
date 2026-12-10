# 安全政策

這是個人專案。發現安全問題時，請用 GitHub 的 **Security → Report a vulnerability**（私下回報），不要開公開 issue。

本 repo 的規則：

- 不存放任何密鑰、token、帳號登入資料或個人資料。
- 每個 PR 都由 CI 跑 gitleaks 掃描。
- 外部 skill 安裝前必須通過 `scripts/scan_skills.py` 與人工或跨模型審查。
