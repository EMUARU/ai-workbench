<#
.SYNOPSIS
  重新登入 Claude Code（大約每月一次）。加 -Install 會在桌面放「重新登入 Claude」捷徑。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\claude-relogin.ps1 -Install
#>
param([switch] $Install)
$ErrorActionPreference = 'Stop'

if ($Install) {
  $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) '重新登入 Claude.lnk'
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
  $s.WorkingDirectory = $env:USERPROFILE
  $s.Description = 'Sign in to Claude Code again'
  $s.Save()
  Write-Host "已建立捷徑：$lnk"
  return
}

$claude = Get-Command claude -ErrorAction SilentlyContinue
if (-not $claude) {
  Write-Host '找不到 Claude Code（claude）。' -ForegroundColor Red
} else {
  Write-Host '瀏覽器會打開 Claude 的登入頁，按「同意」就好。'
  & $claude.Source auth login
  $code = $LASTEXITCODE
  $status = $null
  try { $status = (& $claude.Source auth status) -join "`n" | ConvertFrom-Json } catch { $status = $null }
  if ($code -eq 0 -and $status -and $status.loggedIn) {
    $until = ''
    if ($status.loginExpiresAt) {
      $end = ([datetime] $status.loginExpiresAt).ToLocalTime()
      $until = "，最晚到 $($end.ToString('yyyy/M/d'))，到期前手機會提醒你"
    }
    Write-Host "登入成功$until。可以關掉這個視窗了。" -ForegroundColor Green
  } else {
    Write-Host '沒有登入成功，關掉視窗後再點一次捷徑就可以重試。' -ForegroundColor Red
  }
}
Read-Host '按 Enter 關閉' | Out-Null
