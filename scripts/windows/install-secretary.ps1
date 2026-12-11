<#
.SYNOPSIS
  安裝祕書：裝好 Python 套件、建立 secretary 指令、把祕書規則寫進 OpenClaw 的 AGENTS.md，
  用 openclaw automations 建立三個排程（晨報、晚間收尾、週回顧），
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
  [string] $OpenClaw = 'D:\AI_Workbench\runtime\node\openclaw.cmd',
  [string] $Python   = 'py',
  [string] $TimeZone = 'Asia/Taipei',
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

# 6. 排程
$raw = (& $OpenClaw automations list --all --json) -join "`n"
if ($LASTEXITCODE -ne 0) { throw '讀不到現有排程（openclaw automations list 失敗）' }
$parsed = $raw | ConvertFrom-Json
$allJobs = @(if ($parsed.jobs) { $parsed.jobs } else { $parsed })
function Find-Jobs([string] $Name) { @($allJobs | Where-Object { $_.name -eq $Name }) }

function Add-Job([string] $Name, [string[]] $JobArgs) {
  $found = Find-Jobs $Name
  if ($found.Count -gt 0) {
    if (-not $Recreate) { Write-Host "已存在，略過：$Name"; return }
    foreach ($j in $found) { & $OpenClaw automations remove $j.id | Out-Null }
  }
  & $OpenClaw automations add --name $Name @JobArgs
  if ($LASTEXITCODE -ne 0) { throw "建立排程失敗：$Name" }
  Write-Host "已建立：$Name"
}

$brief = {
  param([string] $Kind, [string] $Ask)
  "執行 $shim brief --kind $Kind 取得素材，依 AGENTS.md 的祕書規則寫給老闆。$Ask 給出最終回覆之前，先執行素材最後一行的 ack 指令。素材完全沒有事項時，先 ack 再回覆 NO_REPLY。"
}

Add-Job '祕書：晨報' @('--cron', '30 8 * * *', '--tz', $TimeZone, '--session', 'main',
  '--message', (& $brief 'morning' '寫成晨報，不超過 12 行：今天行程、最急的三件事、需要老闆決定的事（附推薦）。'))

# 舊版的「祕書：白天檢查」用觸發腳本，會卡住 Gateway：有的話刪掉
foreach ($j in (Find-Jobs '祕書：白天檢查')) {
  & $OpenClaw automations remove $j.id | Out-Null
  Write-Host '已移除舊的：祕書：白天檢查'
}

Add-Job '祕書：晚間收尾' @('--cron', '0 21 * * *', '--tz', $TimeZone, '--session', 'main',
  '--message', (& $brief 'evening' '寫成晚間收尾，不超過 8 行：今天完成了什麼、還沒完成的承諾、明天第一件事；逾期的事問老闆要延後還是放掉（附推薦）。'))

Add-Job '祕書：週回顧' @('--cron', '0 20 * * 0', '--tz', $TimeZone, '--session', 'main',
  '--message', (& $brief 'weekly' '寫成週回顧，不超過 12 行：本週完成、拖延最久的承諾、平台出過的問題、額度使用、下週建議的三件事。'))

Write-Host ''
Write-Host '完成。要在手機收到推播：用手機瀏覽器開 OpenClaw 網頁，加到主畫面，從主畫面打開後到 Settings → Notifications 開啟通知。'
