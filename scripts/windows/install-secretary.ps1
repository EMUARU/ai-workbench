<#
.SYNOPSIS
  安裝祕書：裝好 Python 套件、建立 secretary 指令、把祕書規則寫進 OpenClaw 的 AGENTS.md，
  用 secretary jobs 建立 OpenClaw 的三個排程（晨報、晚間收尾、週回顧），
  白天檢查則在 OpenClaw 外面背景執行（登入 Windows 時自動啟動）。

.DESCRIPTION
  白天檢查每 30 分鐘由 Python 比對有沒有新事；沒有就完全不碰 OpenClaw、不叫模型、不花額度，
  有新事才用 openclaw system event 叫代理寫提醒。
  （不用 OpenClaw 的觸發腳本：在 2026.12.8 每次評估都讓 Gateway 卡住約 3 分鐘。）
  可以重複執行：已存在的排程會略過（加 -Recreate 則先刪再建）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\install-secretary.ps1 `
    -RepoDir   D:\AI_Workbench\ai-workbench `
    -Config    D:\AI_Workbench\ai-workbench-data\config\secretary.toml `
    -Workspace D:\AI_Workbench\openclaw-workspace
#>
param(
  [Parameter(Mandatory)] [string] $RepoDir,
  [Parameter(Mandatory)] [string] $Config,
  [Parameter(Mandatory)] [string] $Workspace,
  [string] $VenvDir  = 'D:\AI_Workbench\doctor-venv',
  [string] $BinDir   = 'D:\AI_Workbench\bin',
  [string] $Python   = 'py',
  [switch] $Recreate,
  [switch] $SkipAutomations
)
$ErrorActionPreference = 'Stop'
# 讀 openclaw 輸出時用 UTF-8，否則 PowerShell 5.1 會把中文排程名稱讀壞（2026-12-11 因此重複建立排程）
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)
if (-not (Test-Path $Config)) { throw "找不到設定檔：$Config" }
if (-not (Test-Path $Workspace)) { throw "找不到 OpenClaw workspace：$Workspace" }

# 1. Python 套件（和 doctor 共用同一個專用環境）
if (-not (Test-Path "$VenvDir\Scripts\python.exe")) {
  if ($Python -eq 'py') { & py -3.12 -m venv $VenvDir } else { & $Python -m venv $VenvDir }
}
& "$VenvDir\Scripts\python.exe" -m pip install --quiet -e $RepoDir
if ($LASTEXITCODE -ne 0) { throw 'pip install 失敗' }

# 2. secretary 指令（OpenClaw 代理和觸發腳本都用這個）
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$shim = Join-Path $BinDir 'secretary.cmd'
$shimText = "@echo off`r`nchcp 65001 >nul`r`n`"$VenvDir\Scripts\python.exe`" -m ai_workbench.secretary --config `"$Config`" %*`r`n"
[IO.File]::WriteAllText($shim, $shimText, [Text.UTF8Encoding]::new($false))

# 3. 先跑一次只讀檢查
& $shim observe
if ($LASTEXITCODE -ne 0) { throw 'secretary observe 失敗，請看上面的錯誤' }

# 4. 祕書規則寫進 AGENTS.md（只替換祕書區塊，其餘內容不動）
& $shim orders --write (Join-Path $Workspace 'AGENTS.md')
if ($LASTEXITCODE -ne 0) { throw '寫入 AGENTS.md 失敗' }

# 5. 白天檢查：背景常駐，登入時自動啟動（和 doctor 一樣放在「啟動」資料夾）
$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'AI Workbench Secretary.lnk'
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = "$VenvDir\Scripts\pythonw.exe"
$sc.Arguments = "-m ai_workbench.secretary --config `"$Config`" watch"
$sc.WorkingDirectory = $VenvDir
$sc.WindowStyle = 7
$sc.Description = 'AI Workbench secretary check-ins'
$sc.Save()
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
  Where-Object { $_.CommandLine -like '*ai_workbench.secretary*watch*' }
if (-not $running) {
  Start-Process -FilePath "$VenvDir\Scripts\pythonw.exe" `
    -ArgumentList @('-m', 'ai_workbench.secretary', '--config', "`"$Config`"", 'watch') `
    -WorkingDirectory $VenvDir -WindowStyle Hidden
}
Write-Host "白天檢查已在背景執行：$lnk"

if ($SkipAutomations) { Write-Host '已略過排程建立'; exit 0 }

# 6. 排程（晨報、晚間收尾、週回顧）：由 Python 比對與建立，已存在就略過、重複的會刪掉
#    （以前在 PowerShell 比對中文名稱，0.4.x 在筆電上兩次重複建立排程）
$jobArgs = @('jobs')
if ($Recreate) { $jobArgs += '--recreate' }
& $shim @jobArgs
if ($LASTEXITCODE -ne 0) { throw '建立排程失敗，請看上面的訊息' }

Write-Host ''
Write-Host '完成。手機推播：在手機裝 ntfy App，訂閱 secretary.toml [push] 的 ntfy_topic，再執行 secretary push "測試" 確認。'
