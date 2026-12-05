# compass · 记忆单向同步到云端 · Windows 计划任务注册
# ---------------------------------------------------------------------------
# 注册一个每小时的计划任务,运行 ops/memory_sync_task.ps1 → ops/memory_sync_to_cloud.py run:
# 把本机 <project>/memory/ 下的 md 单向送到云端记忆库(只增不删,认排除清单)。
# 错过的时点会补跑,电池供电也跑:这台笔记本常待机,2026-12-05 审计席两天没出读数就吃在这两个默认值上。
# 可重复运行(覆盖同名任务)。以当前用户运行,不要用 SYSTEM:
#     powershell -ExecutionPolicy Bypass -File ops\setup_memory_sync_task.ps1
# 注销:
#     schtasks /Delete /TN compass-memory-sync /F
# 前提:本机能免密 `ssh cloud`;排除清单 ~/.claude/.cache/memory_sync_exclusions.txt 存在(没有它脚本会拒绝发送)。

$ErrorActionPreference = "Stop"

$TaskName = "compass-memory-sync"
$Wrapper  = Join-Path $PSScriptRoot "memory_sync_task.ps1"
if (-not (Test-Path $Wrapper)) { throw "wrapper not found: $Wrapper" }

$Action    = New-ScheduledTaskAction -Execute "powershell" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Wrapper`""
$Trigger   = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(10) -RepetitionInterval (New-TimeSpan -Hours 1)
$Settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description "compass: one-way sync of this laptop's markdown memory to the cloud store (adds/updates only)" -Force | Out-Null
$registered = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Output "registered: $($registered.TaskName) | state $($registered.State) | next run $($info.NextRunTime)"
Write-Output "run now:  powershell -NoProfile -ExecutionPolicy Bypass -File `"$Wrapper`""
Write-Output "remove:   schtasks /Delete /TN $TaskName /F"
