# 记忆同步到云端的包装(计划任务 compass-memory-sync 每小时调用;只增不删,认排除清单)
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Force "runtime\sync" | Out-Null
$PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'   # Windows PowerShell 5.1 的重定向默认写 UTF-16,日志改成 UTF-8
Add-Content -Path "runtime\sync\memory_sync.log" -Value ("== " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss")) -Encoding utf8
& "C:\Python312\python.exe" "ops\memory_sync_to_cloud.py" run *>> "runtime\sync\memory_sync.log"
