#!/bin/bash
# V5 Memory Plugin · UserPromptSubmit hook entry
# R497 最终版: 三级速度设计——
#   L1 窗内(纯内建,零进程,<0.1s): echo 节流标记,只跳过卡片召回(原文召回照常)
#   L2 窗外: daemon ping 探活(python -c 2s) 不通→提示退出(原文召回此时已经做完) / 通→ python recall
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

# R-2026-12-10 · MSYS 的 timeout 杀不动原生 Windows python(10/9 定谳同族坑),daemon 忙时
# recall.py 挂住 → hook 超 harness 60s 上限、harness 杀掉 bash 后孤儿进程攥着输出管道
# → 对话框卡在 "running hook" 数十分钟(2026-12-10 用户实报 40m)。改用 python
# subprocess.run(timeout=) 当监督者:Windows 上超时走 TerminateProcess,对原生子进程
# 有效。退出码 124 与 coreutils timeout 对齐,下游 rc=124 逻辑不变。
_SUP='
import subprocess, sys
to = float(sys.argv[2])
cmd = [sys.executable, sys.argv[1]] + sys.argv[3:]
try:
    r = subprocess.run(cmd, input=sys.stdin.read(), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=to)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    sys.exit(r.returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)
'

THROTTLE_MIN="${COMPASS_THROTTLE_MIN:-10}"
INPUT="$(cat 2>/dev/null)"

CARDS_SKIP=""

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
                echo "[nautilus-compass-recall 卡片召回在节流窗内·设计如此非故障 · window ${THROTTLE_MIN}min · ${REMAIN}s remain;原文召回照常]"
                CARDS_SKIP=1
            fi
        fi
    fi
fi

# ---- L3b: 原文召回(2026-12-06)· 用户定调:compass 是原文存储、用到时召回,不靠记忆碎片 ----
# 每一轮都查,不受下面卡片召回的节流窗影响。从会话原始记录、四类原文缓存(邮件、GitHub 议题、平台函件、
# 仓库自身文档)里找出说过的原话,带出处。只收覆盖率≥0.6 的命中,免得长提示只沾一个常用词就注入。
# 词法检索、不吃模型、不吃 daemon;20 秒兜底。
VH=""
# R-2026-12-11 · verbatim 短节流窗(用户批):实测每轮 14-25s,同 session 窗内跳过。
# 默认 3 分钟,COMPASS_VERBATIM_THROTTLE_MIN 覆盖,0=恢复 12-06"每轮都查"原定调。
# 依赖卡片节流算出的 SAFE(COMPASS_THROTTLE_MIN=0 时 SAFE 为空→节流自动失效,同回原样)。
# 戳在过了≥8字检查之后、执行之前预置——短提示不烧窗,超时也节流。
VT_MIN="${COMPASS_VERBATIM_THROTTLE_MIN:-3}"
VT_SKIP=""
VSTATE=""
if [ "$VT_MIN" != "0" ] && [ "$VT_MIN" -gt 0 ] 2>/dev/null && [ -n "$SAFE" ]; then
    VSTATE="$HOME/.cache/compass_hook_throttle/${SAFE}_vb.json"
    VLAST=""
    if [ -f "$VSTATE" ]; then
        IFS= read -r VLINE < "$VSTATE" 2>/dev/null
        VLAST="${VLINE#*\"ts\"}"
        VLAST="${VLAST#*:}"
        VLAST="${VLAST%%,*}"
        VLAST="${VLAST//[^0-9.]/}"
    fi
    if [ -n "$VLAST" ]; then
        VAGE=$(( ${EPOCHSECONDS:-$(date +%s)} - ${VLAST%.*} ))
        VREM=$((VT_MIN * 60 - VAGE))
        if [ "$VREM" -gt 0 ] 2>/dev/null; then
            VT_SKIP=1
        fi
    fi
fi
if [ -f "$PLUGIN_DIR/ops/verbatim_recall.py" ] && [ -n "${INPUT:-}" ]; then
    VQ=$(printf '%s' "$INPUT" | "$PYTHON" -c 'import json,sys
try:
    print((json.load(sys.stdin).get("prompt") or "")[:160].replace("\n"," ").replace("\r"," "))
except Exception:
    pass' 2>/dev/null)
    if [ -z "$VT_SKIP" ] && [ "${#VQ}" -ge 8 ]; then    # 泛泛的短提示("继续""好的")不查原文,照旧走卡片;窗内也跳
        if [ -n "$VSTATE" ]; then
            mkdir -p "$HOME/.cache/compass_hook_throttle" 2>/dev/null
            printf '{"ts": %s}' "${EPOCHSECONDS:-$(date +%s)}" > "$VSTATE" 2>/dev/null
        fi
        VH=$(printf '%s' "$INPUT" | "$PYTHON" -c "$_SUP" "$PLUGIN_DIR/ops/verbatim_recall.py" 20 "$VQ" --top 3 --days 90 --min-coverage 0.6 --source all 2>/dev/null | sed -n '3,$p')
        if [ -n "$VH" ]; then
            echo "[nautilus-compass-verbatim · 过去 90 天里说过的原话(带出处,打开核对)]"
            echo "$VH"
        fi
    fi
fi

if [ -z "${VH:-}" ] && [ -z "${CARDS_SKIP:-}" ]; then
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
fi

if [ -z "${VH:-}" ] && [ -z "${CARDS_SKIP:-}" ]; then
# ---- L3: 卡片召回(2026-12-06 起:原文召回没有命中、不在节流窗里、守护进程应答,三条都满足才查;卡片只是目录,不是依据) ----
# R563(2026-11-04): L3 客户端硬超时 45s。窗口过期首跑若撞上 daemon re-embed
# (BGE CPU 嵌入实测 41.7~128.4s/批)或 idle-unload 后懒加载(~30s),recall.py
# 挂等>60s 必触发 harness hook timeout(输出丢弃+报错刷屏)。到点自退:daemon
# 后台 re-embed 继续完成入库,下一轮 recall 即快路径(实测 1.9s)。
# 预算:2s(ping)+45s(recall)+开销 < 60s harness 限。rc=124 才提示,其余失败保持静默 fail-soft。
_L3_TIMEOUT=45
if [ -n "$INPUT" ]; then
    printf '%s' "$INPUT" | "$PYTHON" -c "$_SUP" "$PLUGIN_DIR/recall.py" "$_L3_TIMEOUT" 2>/dev/null
else
    "$PYTHON" -c "$_SUP" "$PLUGIN_DIR/recall.py" "$_L3_TIMEOUT" < /dev/null 2>/dev/null
fi
rc=$?
# 2026-12-06(平台实测后来函,附测过的补丁): recall.py 开跑前就写节流戳;超时被杀后戳还在,之后十分钟不再尝试。
# 平台一个会话 16 次钩子:12 次等满超时、4 次落在由此产生的节流窗里,注入 0 次。
# 这里不删戳(删了每一轮都会再等满一次),而是把戳拨回到"只剩一分钟":下一轮最多再等一分钟。
if [ "$rc" -eq 124 ]; then
    echo "[nautilus-compass-recall 慢路径超时${_L3_TIMEOUT}s,本轮跳过注入;一分钟后重试]"
    if [ -n "${STATE:-}" ]; then
        printf '{"ts": %s}' "$(( ${EPOCHSECONDS:-$(date +%s)} - (THROTTLE_MIN - 1) * 60 ))" > "$STATE" 2>/dev/null
    fi
fi
# 结果留痕(每个走到卡片召回的轮次一行),给审计席读"近 24 小时成功几次、超时几次"
printf '{"ts":"%s","session":"%s","rc":%s}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${SAFE:-anon}" "$rc" >> "$PLUGIN_DIR/.cache/hook_outcomes.jsonl" 2>/dev/null

fi

exit 0
