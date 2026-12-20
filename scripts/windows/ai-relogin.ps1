<#
.SYNOPSIS
  重新登入 AI：列出 Claude、ChatGPT、Codex、Muse，選哪一家就開哪一家的登入。
  加 -Install 會在桌面放「重新登入 AI」捷徑。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\ai-relogin.ps1 -Install
#>
param([switch] $Install)
$ErrorActionPreference = 'Stop'

if ($Install) {
  $desktop = [Environment]::GetFolderPath('Desktop')
  $lnk = Join-Path $desktop '重新登入 AI.lnk'
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
  $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
  $s.WorkingDirectory = $env:USERPROFILE
  $s.Description = 'Sign in to the AI tools again'
  $s.Save()
  Write-Host "已建立捷徑：$lnk"
  return
}

# 工具寫到 stderr 的訊息不算錯誤，只看結束碼。
$ErrorActionPreference = 'Continue'

$items = @(
  @{ Name = 'Claude'; Exe = 'claude'; Login = @('auth', 'login'); Check = @('auth', 'status') }
  @{ Name = 'ChatGPT（OpenClaw 用）'; Exe = 'openclaw'
     Login = @('models', 'auth', 'login', '--provider', 'openai'); Check = $null }
  @{ Name = 'Codex'; Exe = 'codex'; Login = @('login'); Check = @('login', 'status') }
  @{ Name = 'Muse'; Exe = 'muse'; Login = @('login'); Check = @('usage') }
)

while ($true) {
  Write-Host ''
  Write-Host '要重新登入哪一家？'
  for ($i = 0; $i -lt $items.Count; $i++) { Write-Host "  $($i + 1). $($items[$i].Name)" }
  $pick = Read-Host '輸入數字後按 Enter（直接按 Enter 結束）'
  if (-not $pick) { return }
  $n = 0
  if (-not [int]::TryParse($pick, [ref] $n) -or $n -lt 1 -or $n -gt $items.Count) {
    Write-Host '請輸入清單裡的數字。' -ForegroundColor Yellow
    continue
  }
  $item = $items[$n - 1]
  $cmd = Get-Command $item.Exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $cmd) {
    Write-Host "這台電腦找不到 $($item.Exe)。" -ForegroundColor Red
    continue
  }
  Write-Host '照著畫面或瀏覽器的指示按同意就好。'
  $login = $item.Login
  $global:LASTEXITCODE = $null  # 程式沒啟動時，不會誤用上一次的結束碼
  & $cmd.Source @login
  $ok = $LASTEXITCODE -eq 0
  if ($ok -and $item.Check) {
    $check = $item.Check
    $global:LASTEXITCODE = $null
    & $cmd.Source @check | Out-Null
    $ok = $LASTEXITCODE -eq 0
  }
  if ($ok) { Write-Host "$($item.Name) 登入成功。" -ForegroundColor Green }
  else { Write-Host "$($item.Name) 沒有登入成功，可以再選一次重試。" -ForegroundColor Red }
}
