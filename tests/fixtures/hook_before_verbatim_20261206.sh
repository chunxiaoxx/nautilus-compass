#!/bin/bash
# V5 Memory Plugin · UserPromptSubmit hook entry
# R497 最终版: 三级速度设计——
#   L1 窗内(纯内建,零进程,<0.1s): echo 节流标记 exit
#   L2 窗外: daemon ping 探活(python -c 2s) 不通→提示退出 / 通→ python recall
#   fail-safe: 任何探测异常都走 L2 全量(recall fail-soft 兜底)

PLUGIN_DIR="$(dirname "$(readlink -f "$0")")"

PYTHON=""
# R537 · python 候选链修复(2026-10-14): v5 venv 已迁移不存在→首选 compass 本仓 venv
# (daemon 9796 即此解释器);再退系统 python。旧的静默 fallback 链全断致探活假阴性。
for _cand in "/c/Users/chunx/Projects/nautilus-compass/.venv/Scripts/python.exe"              "/c/Users/chunx/Projects/nautilus-v5/.venv/Scripts/python.exe"; do
    if [ -x "$_cand" ]; then
        PYTHON="$_cand"
        break
    fi
done
if [ -z "$PYTHON" ] && command -v python3 &> /dev/null; then
    PYTHON="python3"
elif [ -z "$PYTHON" ] && command -v python &> /dev/null; then
    PYTHON="python"
fi

if [ -z "$PYTHON" ]; then
    exit 0
fi

THROTTLE_MIN="${COMPASS_THROTTLE_MIN:-10}"
INPUT="$(cat 2>/dev/null)"

# ---- L1: T5 窗内判定(纯 bash 内建,零外部进程) ----
if [ "$THROTTLE_MIN" != "0" ] && [ "$THROTTLE_MIN" -gt 0 ] 2>/dev/null; then
    SID="${INPUT#*\"session_id\"}"
    SID="${SID#*:}"
    SID="${SID#*\"}"
    SID="${SID%%\"*}"
    if [ -n "$SID" ]; then
        SAFE="${SID//[^a-zA-Z0-9_-]/_}"
        SAFE="${SAFE:0:80}"
        [ -z "$SAFE" ] && SAFE="anon"
        STATE="$HOME/.cache/compass_hook_throttle/${SAFE}.json"
        NOW="${EPOCHSECONDS:-$(date +%s)}"
        LAST=""
        if [ -f "$STATE" ]; then
            IFS= read -r LINE < "$STATE" 2>/dev/null
            LAST="${LINE#*\"ts\"}"
            LAST="${LAST#*:}"
            LAST="${LAST%%,*}"
            LAST="${LAST//[^0-9.]/}"
        fi
        if [ -n "$LAST" ]; then
            AGE=$((NOW - ${LAST%.*}))
            REMAIN=$((THROTTLE_MIN * 60 - AGE))
            if [ "$REMAIN" -gt 0 ] 2>/dev/null; then
                echo "[nautilus-compass-recall 节流窗内·设计如此非故障 · window ${THROTTLE_MIN}min · ${REMAIN}s remain]"
                exit 0
            fi
        fi
    fi
fi

# ---- L2: daemon 探活(窗外才探;不通则提示退出,绝不进慢路径) ----
PING_OK=0
"$PYTHON" -c "
import socket,sys
try:
    s=socket.socket();s.settimeout(2.0);s.connect(('127.0.0.1',9876))
    s.sendall(b'{\"action\":\"ping\"}\n')
    sys.exit(0 if b'pong' in s.recv(1024) else 1)
except Exception: sys.exit(1)" 2>/dev/null && PING_OK=1

if [ "$PING_OK" != "1" ]; then
    echo "[nautilus-compass-recall daemon 未就绪,本轮跳过注入(不阻塞)]"
    # 2026-10-20 修复:此前未就绪=本 session 其余时间全静默(UserPromptSubmit 从不拉起,
    # 只能等下次 SessionStart)。改为后台踢一次 daemon_start.sh(nohup 脱钩,不占 hook 时限;
    # 实测冷启动 5.3s,下一条 prompt 起即恢复);并发/重复踢由 daemon_start.sh 自身
    # mkdir 竞态锁去重,不会双实例。
    nohup bash "$PLUGIN_DIR/daemon_start.sh" >> "$PLUGIN_DIR/.cache/daemon.log" 2>&1 &
    disown 2>/dev/null
    exit 0
fi

# ---- L3: 全量 recall ----
# R563(2026-11-04): L3 客户端硬超时 45s。窗口过期首跑若撞上 daemon re-embed
# (BGE CPU 嵌入实测 41.7~128.4s/批)或 idle-unload 后懒加载(~30s),recall.py
# 挂等>60s 必触发 harness hook timeout(输出丢弃+报错刷屏)。到点自退:daemon
# 后台 re-embed 继续完成入库,下一轮 recall 即快路径(实测 1.9s)。
# 预算:2s(ping)+45s(recall)+开销 < 60s harness 限。rc=124 才提示,其余失败保持静默 fail-soft。
_L3_TIMEOUT=45
if [ -n "$INPUT" ]; then
    printf '%s' "$INPUT" | timeout "$_L3_TIMEOUT" "$PYTHON" "$PLUGIN_DIR/recall.py" 2>/dev/null
else
    timeout "$_L3_TIMEOUT" "$PYTHON" "$PLUGIN_DIR/recall.py" 2>/dev/null
fi
rc=$?
if [ "$rc" -eq 124 ]; then
    echo "[nautilus-compass-recall 慢路径超时${_L3_TIMEOUT}s,本轮跳过注入;daemon 后台 re-embed 完成后下轮恢复]"
fi

exit 0
