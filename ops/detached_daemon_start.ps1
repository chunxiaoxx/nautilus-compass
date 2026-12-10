# Detached daemon starter · 2026-09-15
# ================================================================
# 9/15 死因专项结论:daemon 三连死均为"宿主控制台连坐"(无崩溃记录/无 OOM 事件/
# 无 traceback,daemon 与 v5 python 同批蒸发)。旧链 nohup python 在 Windows 上
# 仍挂 bash 控制台对象,关窗/会话树关闭即连坐。
# 本启动器:pythonw(无控制台)+ Start-Process(独立进程对象)→ 控制台杀手免疫。
# 幂等:活着就退出;半死(端口在听无响应)先精确清场再拉起。
#
# R-2026-12-11 · 探活改三态(用户批,治两个盲区):
#   ①旧逻辑二值:ping 3 秒读预算内不回 ok = 死 → 杀掉重启。daemon 健康地忙
#     (BGE 嵌入一批 41~128s、recall 6.9s 实测)时会被每 10 分钟一轮地杀掉重嵌,
#     嵌入队列永远清不完——kill-loop 嫌疑人。
#   ②真楔死无人拉(11/17 Mac 侧同族:busy 不重启 → 楔死数小时;12-10 本机
#     ping 失败数分钟无人管)。
#   三态:ok=ping 回 ok → 清 busy 戳、不动;busy=TCP 连得上但 ping 没回 ok →
#     记 busy 连续时长,30 分钟内不动手,超阈值视为楔死 → 精确清场重启;
#     dead=端口都不听 → 直接清场重启。
$ErrorActionPreference = 'Continue'
$Dir      = 'C:\Users\chunx\.claude\plugins\nautilus-compass'
$Pythonw  = "C:\Users\chunx\Projects\nautilus-compass\.venv\Scripts\pythonw.exe"
$LogFile  = Join-Path $Dir '.cache\detached_wd.log'
$TokenFile = Join-Path $HOME '.claude\.cache\compass_daemon_token'
$BusyStamp = Join-Path $Dir '.cache\daemon_busy_since.txt'
$BusyMaxMin = 30

function Write-Log([string]$m) {
  try { [System.IO.File]::AppendAllText($LogFile, "$(Get-Date -Format 'MM-dd HH:mm:ss') $m`r`n") } catch {}
}

# 返回 'ok' | 'busy' | 'dead';TCP 连不上=dead,连得上但 ping 不回 ok=busy
function Get-DaemonState {
  $c = New-Object System.Net.Sockets.TcpClient
  try {
    $t = $c.ConnectAsync('127.0.0.1', 9876)
    if (-not $t.Wait(1500)) { $c.Close(); return 'dead' }
  } catch { try { $c.Close() } catch {}; return 'dead' }
  try {
    $tok = (Get-Content $TokenFile -Raw).Trim()
    $s = $c.GetStream(); $s.ReadTimeout = 5000
    $req = ('{"action":"ping","token":"' + $tok + '"}' + "`n")   # ping 必带 \n(9/8 gotcha)
    $b = [System.Text.Encoding]::UTF8.GetBytes($req)
    $s.Write($b, 0, $b.Length)
    $buf = New-Object byte[] 2048
    $n = $s.Read($buf, 0, $buf.Length)
    if ([System.Text.Encoding]::UTF8.GetString($buf, 0, $n) -match '"ok"') { return 'ok' } else { return 'busy' }
  } catch { return 'busy' } finally { try { $c.Close() } catch {} }
}

$State = Get-DaemonState

if ($State -eq 'ok') {
  if (Test-Path $BusyStamp) { Remove-Item $BusyStamp -Force -ErrorAction SilentlyContinue }
  Write-Log 'alive · no-op'
  exit 0
}

if ($State -eq 'busy') {
  $now = Get-Date
  $since = $null
  if (Test-Path $BusyStamp) {
    try { $since = [datetime]::Parse((Get-Content $BusyStamp -Raw).Trim()) } catch { $since = $null }
  }
  if (-not $since) {
    try { [System.IO.File]::WriteAllText($BusyStamp, $now.ToString('o')) } catch {}
    Write-Log 'busy first seen · no-op (embedding is fine)'
    exit 0
  }
  $mins = [int]($now - $since).TotalMinutes
  if ($mins -lt $BusyMaxMin) {
    Write-Log ("busy {0}min · no-op (<{1}m, healthy embedding)" -f $mins, $BusyMaxMin)
    exit 0
  }
  Write-Log ("busy {0}min ≥ {1}m · wedged, precise-restart" -f $mins, $BusyMaxMin)
}

# dead 或 busy 超阈值 → 精确清场 + 重启
$conn = Get-NetTCPConnection -LocalPort 9876 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn -and $conn.OwningProcess) {
  Write-Log ("half-dead PID {0} · precise kill" -f $conn.OwningProcess)
  Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 2
}
if (Test-Path $BusyStamp) { Remove-Item $BusyStamp -Force -ErrorAction SilentlyContinue }

if (-not (Test-Path $Pythonw)) { Write-Log "pythonw missing: $Pythonw"; exit 1 }
# 与 daemon_start.sh 同一组环境(2026-12-08 补):9/15 起守护进程改由本脚本拉起,这三个变量没带上,
# 本机的重排一直是关着的(recall 只有稠密序);daemon_start.sh 里那三行.export 从来没生效过。
$env:COMPASS_PROD_RERANK = '1'
$env:COMPASS_RERANK_REMOTE = '192.168.5.120:8401'   # Mac mini 上的重排服务(R561);Mac 关机时守护进程进冷却、用稠密序
$env:COMPASS_RERANK_REMOTE_TIMEOUT = '4'
# 守护进程只跟本机与局域网里的地址打交道(9876、Mac mini 的 8400/8401),不带任何代理:
# 从交互 shell 里手动拉起时继承来的 HTTPS_PROXY=socks5h://… 让每一次召回都失败过(2026-12-08)。
foreach ($name in 'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy') {
  Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
Start-Process -FilePath $Pythonw -ArgumentList "`"$Dir\daemon.py`"" -WorkingDirectory $Dir -WindowStyle Hidden
Write-Log 'started detached (pythonw)'
