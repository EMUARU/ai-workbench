<#
.SYNOPSIS
  重新登入 AI：列出設定檔裡啟用的廠商，選哪一家就開哪一家的登入。
  加 -Install 會在桌面放「重新登入 AI」捷徑。廠商清單見 docs/vendors.md。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\ai-relogin.ps1 -Install -Python D:\venv\Scripts\python.exe -Config D:\data\secretary.toml
#>
param([switch] $Install, [string] $Python = 'python', [string] $Config = '')
$ErrorActionPreference = 'Stop'

if ($Install) {
  $py = (Get-Command $Python -CommandType Application | Select-Object -First 1).Source
  $more = ''
  if ($Config) { $more = " -Config `"$((Resolve-Path -LiteralPath $Config).Path)`"" }
  $desktop = [Environment]::GetFolderPath('Desktop')
  $lnk = Join-Path $desktop '重新登入 AI.lnk'
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Python `"$py`"$more"
  $s.WorkingDirectory = $env:USERPROFILE
  $s.Description = 'Sign in to the AI tools again'
  $s.Save()
  Write-Host "已建立捷徑：$lnk"
  return
}

$ErrorActionPreference = 'Continue'
$opts = @('-m', 'ai_workbench.vendors')
if ($Config) { $opts += @('--config', $Config) }
$global:LASTEXITCODE = $null  # 程式沒啟動時，不會誤用上一次的結束碼
& $Python @opts
if ($LASTEXITCODE -ne 0) {
  Write-Host '登入選單沒有正常開啟，原因在上面。' -ForegroundColor Red
  Read-Host '按 Enter 關閉' | Out-Null
}
