<#
.SYNOPSIS
  把雲端試用主機最新的一包備份抓回筆電、核對雜湊、留最近 7 包（docs/cloud-trial.md）。

.DESCRIPTION
  加 -Install 會建立每天的工作排程；那時筆電關著，就等下次開機後補跑。
  只有筆電連去雲端，雲端連不到筆電。備份含雲端那邊的登入資料，只放這台電腦，不進任何 repo。
  抓不到就寫進記錄檔；超過 3 天都沒有新的備份才推播一次。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\pull-cloud-backup.ps1 -Install
#>
param(
  [string] $CloudHost = 'aiw-cloud',
  [string] $Dest      = 'D:\AI_Workbench\backups\cloud',
  [string] $Secretary = 'D:\AI_Workbench\bin\secretary.cmd',
  [int]    $Keep      = 7,
  [switch] $Install
)
$ErrorActionPreference = 'Stop'
$task = 'AI Workbench Cloud Backup'

if ($Install) {
  $arg = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" -CloudHost $CloudHost -Dest `"$Dest`" -Secretary `"$Secretary`" -Keep $Keep"
  Register-ScheduledTask -TaskName $task -Force `
    -Action (New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg) `
    -Trigger (New-ScheduledTaskTrigger -Daily -At '12:30') `
    -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) | Out-Null
  Write-Host "已建立每天的排程：$task"
}

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$log = Join-Path $Dest 'pull.log'
$part = Join-Path $Dest '.part'
$opts = @('-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20')
function Get-Packs { @(Get-ChildItem $Dest -Directory -Filter 'aiw-2*' | Sort-Object Name) }

try {
  $name = & ssh @opts "aiw@$CloudHost" 'ls -1 backups | grep -E "^aiw-[0-9]{8}-[0-9]{6}$" | tail -n 1'
  if ($LASTEXITCODE -ne 0 -or $name -notmatch '^aiw-\d{8}-\d{6}$') { throw '連不上雲端主機，或那邊還沒有備份' }
  if (-not (Test-Path (Join-Path $Dest $name))) {
    if (Test-Path $part) { Remove-Item $part -Recurse -Force }
    & scp @opts -q -r "aiw@${CloudHost}:backups/$name" $part
    if ($LASTEXITCODE -ne 0) { throw '下載中斷' }
    $sums = @(Get-Content (Join-Path $part 'SHA256SUMS'))
    if ($sums.Count -ne 2) { throw '備份裡的雜湊清單不完整' }
    foreach ($line in $sums) {
      $want, $file = $line -split '\s+', 2
      $got = (Get-FileHash (Join-Path $part $file) -Algorithm SHA256).Hash
      if ($got -ne $want) { throw "$file 的內容和雲端不一樣" }
    }
    Move-Item $part (Join-Path $Dest $name)
  }
  Get-Packs | Select-Object -SkipLast $Keep | Remove-Item -Recurse -Force
  Add-Content $log "$(Get-Date -Format s) ok $name" -Encoding UTF8
  Write-Host "已有最新的備份：$name"
} catch {
  Add-Content $log "$(Get-Date -Format s) 失敗：$_" -Encoding UTF8
  $told = Join-Path $Dest 'told'
  $last = Get-Packs | Select-Object -Last 1
  $old = $last -and $last.Name.Substring(4, 8) -lt (Get-Date).AddDays(-3).ToString('yyyyMMdd')
  $quiet = (Test-Path $told) -and (Get-Item $told).LastWriteTime -gt (Get-Date).AddDays(-3)
  if ($old -and -not $quiet) {
    & $Secretary push '雲端主機的備份超過 3 天沒抓到' | Out-Null
    Set-Content $told ''
  }
  Write-Host "沒抓到：$_"
  exit 1
}
