<#
.SYNOPSIS
  安裝平台自我修復（doctor）：建立專用 Python 環境，登入 Windows 時自動在背景執行，每 5 分鐘檢查一輪。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\windows\install-doctor.ps1 `
    -RepoDir D:\AI_Workbench\ai-workbench `
    -Config  D:\AI_Workbench\ai-workbench-data\config\doctor.toml
#>
param(
  [Parameter(Mandatory)] [string] $RepoDir,
  [Parameter(Mandatory)] [string] $Config,
  [string] $VenvDir = 'D:\AI_Workbench\doctor-venv',
  [string] $Python = 'py'
)
$ErrorActionPreference = 'Stop'

if (-not (Test-Path $Config)) { throw "找不到設定檔：$Config" }

# 1. 專用 Python 環境（不影響系統）
if (-not (Test-Path "$VenvDir\Scripts\python.exe")) {
  if ($Python -eq 'py') { & py -3.12 -m venv $VenvDir } else { & $Python -m venv $VenvDir }
}
& "$VenvDir\Scripts\python.exe" -m pip install --quiet --upgrade pip
& "$VenvDir\Scripts\python.exe" -m pip install --quiet -e $RepoDir

# 2. 先跑一次只讀檢查，確認設定可用
& "$VenvDir\Scripts\python.exe" -m ai_workbench.doctor check --config $Config
Write-Host "（上面是目前狀態；非 ok 的項目會在背景自動處理）"

# 3. 登入時自動啟動（和 OpenClaw Gateway 一樣放在「啟動」資料夾）
$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'AI Workbench Doctor.lnk'
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = "$VenvDir\Scripts\pythonw.exe"
$s.Arguments = "-m ai_workbench.doctor watch --config `"$Config`""
$s.WorkingDirectory = $VenvDir
$s.WindowStyle = 7
$s.Description = 'AI Workbench self-healing doctor'
$s.Save()

# 4. 現在就啟動（若已在跑就略過）
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
  Where-Object { $_.CommandLine -like '*ai_workbench.doctor watch*' }
if (-not $running) {
  Start-Process -FilePath "$VenvDir\Scripts\pythonw.exe" `
    -ArgumentList @('-m', 'ai_workbench.doctor', 'watch', '--config', "`"$Config`"") `
    -WorkingDirectory $VenvDir -WindowStyle Hidden
}
Write-Host "已安裝：$lnk"
