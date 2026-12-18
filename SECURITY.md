# Security policy · 安全政策

Please report vulnerabilities privately through GitHub **Security → Report a vulnerability**, not in a public issue. This is a personal project maintained by one person; expect a reply within a week.

發現安全問題時，請用 GitHub 的 **Security → Report a vulnerability**（私下回報），不要開公開 issue。

本 repo 的規則：

- 不存放任何密鑰、token、帳號登入資料或個人資料。
- 每個 PR 都由 CI 跑 gitleaks 掃描，並用 `scripts/check_private_files.py` 擋下個人資料（見 [docs/data-boundary.md](docs/data-boundary.md)）。
- 外部 skill 安裝前必須通過 `scripts/scan_skills.py` 與人工或跨模型審查。
- AI 工具造成的事故（密鑰外洩、代理做了沒核准的事、異常花費、私密資料跑錯地方）照 [docs/incident-response.md](docs/incident-response.md) 處理；AI 使用紀錄見 [docs/ai-usage-log.md](docs/ai-usage-log.md)。
