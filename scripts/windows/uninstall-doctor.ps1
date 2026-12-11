<# 停止並移除平台自我修復（不刪設定、狀態和事件紀錄）。 #>
$ErrorActionPreference = 'Stop'
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'AI Workbench Doctor.lnk'
if (Test-Path $lnk) { Remove-Item $lnk }
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
  Where-Object { $_.CommandLine -like '*ai_workbench.doctor watch*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId }
Write-Host '已停止並移除自動啟動。'
