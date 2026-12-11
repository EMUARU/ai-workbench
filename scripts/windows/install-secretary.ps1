<#
.SYNOPSIS
  安裝祕書：裝好 Python 套件、建立 secretary 指令、把祕書規則寫進 OpenClaw 的 AGENTS.md，
  再用 openclaw automations 建立四個排程（晨報、白天檢查、晚間收尾、週回顧）。

.DESCRIPTION
  白天檢查每 30 分鐘跑一次「觸發腳本」，由 Python 比對有沒有新事；沒有就不叫模型，不花額度。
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

# 5. 觸發腳本（填入 secretary 指令路徑）
$stateDir = Join-Path (Split-Path $BinDir -Parent) 'secretary-state'
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$trigger = Join-Path $stateDir 'checkin-trigger.js'
$template = Get-Content -Raw -Encoding UTF8 (Join-Path $RepoDir 'plugins\secretary\checkin-trigger.template.js')
# 不加引號：觸發腳本的 exec 在 PowerShell 裡跑，"路徑" checkin 會被當成字串而報錯（路徑不能有空格）
if ($shim -match '\s') { throw "secretary 指令路徑不能有空格：$shim" }
$quoted = ConvertTo-Json $shim
[IO.File]::WriteAllText($trigger, $template.Replace('__SECRETARY_CMD__', $quoted), [Text.UTF8Encoding]::new($false))

if ($SkipAutomations) { Write-Host '已略過排程建立'; exit 0 }

# 6. 排程
$existing = (& $OpenClaw automations list --all --json) -join "`n"
function Add-Job([string] $Name, [string[]] $JobArgs) {
  if ($existing -like "*$Name*") {
    if (-not $Recreate) { Write-Host "已存在，略過：$Name"; return }
    $jobs = $existing | ConvertFrom-Json
    $list = if ($jobs.jobs) { $jobs.jobs } else { $jobs }
    foreach ($j in $list) { if ($j.name -eq $Name) { & $OpenClaw automations remove $j.id | Out-Null } }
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

Add-Job '祕書：白天檢查' @('--every', '30m', '--trigger-script', $trigger, '--session', 'main',
  '--message', '依 AGENTS.md 的祕書規則，把下面的新事項寫成一則簡短提醒發給老闆，最急的放最前面，要決定的附推薦。給出最終回覆之前，先執行最後一行的 ack 指令。')

Add-Job '祕書：晚間收尾' @('--cron', '0 21 * * *', '--tz', $TimeZone, '--session', 'main',
  '--message', (& $brief 'evening' '寫成晚間收尾，不超過 8 行：今天完成了什麼、還沒完成的承諾、明天第一件事；逾期的事問老闆要延後還是放掉（附推薦）。'))

Add-Job '祕書：週回顧' @('--cron', '0 20 * * 0', '--tz', $TimeZone, '--session', 'main',
  '--message', (& $brief 'weekly' '寫成週回顧，不超過 12 行：本週完成、拖延最久的承諾、平台出過的問題、額度使用、下週建議的三件事。'))

Write-Host ''
Write-Host '完成。要在手機收到推播：用手機瀏覽器開 OpenClaw 網頁，加到主畫面，從主畫面打開後到 Settings → Notifications 開啟通知。'
