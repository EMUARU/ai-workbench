<#
.SYNOPSIS
  把雲端試用主機最新的一包備份抓回筆電、核對雜湊、留最近 7 包（docs/cloud-trial.md）。

.DESCRIPTION
  加 -Install 會建立每天的工作排程；那時筆電關著，就等下次開機後補跑。
  用哪一把 SSH 金鑰寫在 ~/.ssh/config 的 aiw-cloud（docs/cloud-trial.md）。只有筆電連去雲端，雲端連不到筆電。備份含雲端那邊的登入資料，只放這台電腦，不進任何 repo。
  每次都寫進記錄檔。抓不到，或雲端自己停止備份，超過 3 天沒有新的備份就推播，之後每 3 天提醒一次。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\pull-cloud-backup.ps1 -Install
#>
param(
  [string] $CloudHost = 'aiw-cloud',
  [string] $Dest      = 'D:\AI_Workbench\backups\cloud',
  [string] $Secretary = 'D:\AI_Workbench\bin\secretary.cmd',
  [int]    $Keep      = 7,
  [int]    $RetryWaitSec = 60,
  [switch] $Install,
  [switch] $WriteLauncher   # 只產生 pull.vbs 就結束（測試用）
)
$ErrorActionPreference = 'Stop'
$task = 'AI Workbench Cloud Backup'

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$since = Join-Path $Dest 'since'   # 從哪天開始等備份；一次都沒成功過時靠它算天數
$today = Get-Date -Format 'yyyyMMdd'
if (-not (Test-Path $since)) { Set-Content $since $today }

if ($Install -or $WriteLauncher) {
  # 工作排程直接開 powershell.exe 會閃一下黑視窗，所以由 wscript 用隱藏視窗啟動
  $run = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$PSCommandPath`" -CloudHost $CloudHost -Dest `"$Dest`" -Secretary `"$Secretary`" -Keep $Keep"
  $launcher = Join-Path $Dest 'pull.vbs'
  # 引號要在外面先換好：寫在字串裡的 $(...) 時，PowerShell 5.1 不會變成兩個
  $quoted = $run.Replace('"', '""')
  "WScript.Quit CreateObject(`"WScript.Shell`").Run(`"$quoted`", 0, True)" | Set-Content $launcher -Encoding Unicode
}
if ($WriteLauncher) { exit 0 }

if ($Install) {
  Register-ScheduledTask -TaskName $task -Force `
    -Action (New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "//B //Nologo `"$launcher`"") `
    -Trigger (New-ScheduledTaskTrigger -Daily -At '12:30') `
    -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) | Out-Null
  Write-Host "已建立每天的排程：$task"
}

$log = Join-Path $Dest 'pull.log'
$part = Join-Path $Dest '.part'
$opts = @('-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4')
$pack = '^aiw-[0-9]{8}-[0-9]{6}$'
function Get-Packs { @(Get-ChildItem $Dest -Directory | Where-Object { $_.Name -cmatch $pack } | Sort-Object Name) }

$failed = $false
try {
  # 筆電剛醒來時 Tailscale 可能還沒連上，所以試 3 次
  foreach ($try in 1..3) {
    $names = @(& ssh @opts "aiw@$CloudHost" 'ls -1 backups | grep -E ''^aiw-[0-9]{8}-[0-9]{6}$'' | tail -n 1')
    if ($LASTEXITCODE -eq 0) { break }
    if ($try -eq 3) { throw '連不上雲端主機' }
    Start-Sleep -Seconds $RetryWaitSec
  }
  if ($names.Count -ne 1 -or $names[0] -cnotmatch $pack) { throw '雲端還沒有備份，或回傳的名稱不對' }
  $name = $names[0]
  # 日期在未來的會永遠排最後：不會被刪，也讓「太久沒備份」永遠不通知。差一天以內當作時鐘誤差
  if ($name.Substring(4, 8) -gt (Get-Date).AddDays(1).ToString('yyyyMMdd')) { throw "$name 的日期在未來" }
  if (-not (Test-Path (Join-Path $Dest $name))) {
    if (Test-Path $part) { Remove-Item $part -Recurse -Force }
    & scp @opts -q -r "aiw@${CloudHost}:backups/$name" $part
    if ($LASTEXITCODE -ne 0) { throw '下載中斷' }
    $sums = @(Get-Content (Join-Path $part 'SHA256SUMS'))
    foreach ($file in 'openclaw.tar.gz', 'data.tar.gz') {
      $want = @($sums | Where-Object { ($_ -split '\s+', 2)[1] -eq $file })
      if ($want.Count -ne 1) { throw "雜湊清單裡 $file 不是剛好一筆" }
      $got = (Get-FileHash (Join-Path $part $file) -Algorithm SHA256).Hash
      if ($got -ne ($want[0] -split '\s+', 2)[0]) { throw "$file 的內容和雲端不一樣" }
    }
    Move-Item $part (Join-Path $Dest $name)
  }
  Get-Packs | Select-Object -SkipLast $Keep | Remove-Item -Recurse -Force
  Add-Content $log "$(Get-Date -Format s) ok $name" -Encoding UTF8
  Write-Host "已有最新的備份：$name"
} catch {
  $failed = $true
  Remove-Item $part -Recurse -Force -ErrorAction SilentlyContinue   # 半包也可能含登入資料
  Add-Content $log "$(Get-Date -Format s) 失敗：$_" -Encoding UTF8
  Write-Host "沒抓到：$_"
}

# 抓取成功也要看日期：雲端停止備份時，每天都會「成功」抓到同一包舊的
$last = Get-Packs | Select-Object -Last 1
$newest = if ($last) { $last.Name.Substring(4, 8) } else { (Get-Content $since -TotalCount 1).Trim() }
if ($newest -lt (Get-Date).AddDays(-3).ToString('yyyyMMdd')) {
  $failed = $true
  Add-Content $log "$(Get-Date -Format s) 超過 3 天沒有新的備份" -Encoding UTF8
  $told = Join-Path $Dest 'told'
  if (-not (Test-Path $told) -or (Get-Item $told).LastWriteTime.Date -le (Get-Date).Date.AddDays(-3)) {
    & $Secretary push '雲端主機超過 3 天沒有新的備份' | Out-Null
    if ($LASTEXITCODE -eq 0) { Set-Content $told '' }   # 沒送到就明天再試
  }
}
if ($failed) { exit 1 }
