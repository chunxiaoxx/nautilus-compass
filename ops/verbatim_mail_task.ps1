# 原文缓存的刷新包装(计划任务 compass-mail-verbatim 每小时调用;全部只读:Gmail 列信取信、gh api 读议题、平台信箱列表、读各仓库的文档)
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Force "runtime\sync" | Out-Null
$PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
Add-Content -Path "runtime\sync\verbatim_mail.log" -Value ("== " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss")) -Encoding utf8
& "C:\Python312\python.exe" -I "ops\verbatim_mail.py" sync --days 30 *>> "runtime\sync\verbatim_mail.log"
& "C:\Python312\python.exe" -I "ops\verbatim_github.py" sync *>> "runtime\sync\verbatim_mail.log"
& "C:\Python312\python.exe" -I "ops\verbatim_platform.py" sync *>> "runtime\sync\verbatim_mail.log"
# 仓库文档先读一遍:第一次进某个项目时,钩子不用等它整个读一遍(只重读改动过的文件)
& "C:\Python312\python.exe" -I "ops\verbatim_repo.py" warm *>> "runtime\sync\verbatim_mail.log"
