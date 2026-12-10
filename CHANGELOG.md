# Changelog

格式依 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本號依 [SemVer](https://semver.org/)。

## [Unreleased]

## [0.1.0] - 2026-12-10

### Added

- 專案骨架：README、MIT 授權、`.gitignore`、開發流程（CONTRIBUTING）、PR 與 issue 範本。
- GitHub Actions CI：lint、單元測試、gitleaks 密鑰掃描、skill 安全掃描。
- 三個自建元件的骨架：路由與額度帳本、分層記憶、評測集執行器。
- `skills/registry.md` 與 skill 範本、`plugins/` 與設定範本。
- 合併到 main 後自動打版本號並建立 Release（`.github/workflows/release.yml`）。
