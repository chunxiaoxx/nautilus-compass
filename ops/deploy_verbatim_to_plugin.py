"""Deploy the verbatim recall to the plugin checkout that this machine's MCP server and hook actually run.

Steps (all on this machine, all reversible):
  1. copy the verbatim_* modules from the repository into the plugin's ops/;
  2. add the `verbatim_recall` tool to the plugin's mcp_server.py (same three insertions as in the repository);
  3. add the verbatim step to the plugin's hook.sh right after the semantic recall.
Backups: <file>.bak-20261206-verbatim next to each file the first time it changes. Prints what it did; safe to re-run
(already-identical pieces are left alone).
Usage: python -I ops/deploy_verbatim_to_plugin.py <repo root> <plugin dir>
"""
import shutil
import sys
from pathlib import Path

repo, plugin = Path(sys.argv[1]), Path(sys.argv[2])
STAMP = "20261206-verbatim"

# 1. the module itself
for name in ("verbatim_recall.py", "verbatim_mail.py", "verbatim_github.py", "verbatim_platform.py"):
    target = plugin / "ops" / name
    if target.exists() and target.read_bytes() == (repo / "ops" / name).read_bytes():
        print(f"ops/{name}: already identical")
    else:
        shutil.copy2(repo / "ops" / name, target)
        print(f"ops/{name}: copied")

# 2. the tool in the plugin's mcp_server.py
server = plugin / "mcp_server.py"
text = server.read_text(encoding="utf-8")
if "verbatim_recall" in text:
    print("mcp_server.py: already carries the tool")
else:
    source = (repo / "mcp_server.py").read_text(encoding="utf-8")
    start = source.index("_VERBATIM_MODULE = None\n")
    end = source.index("\n\nTOOLS = {\n", start)      # the functions only; the tool table that follows is not part of the block
    block = source[start:end] + "\n\n"
    tool_start = source.index('    "verbatim_recall": {\n        "fn": tool_verbatim_recall,')
    tool_end = source.index('    "drift_check": {\n        "fn": tool_drift_check,')
    tools_entry = source[tool_start:tool_end]
    assert text.count("TOOLS = {\n") == 1 and text.count('    "drift_check": {\n        "fn": tool_drift_check,') == 1
    assert text.count('    "thread_recall": "tools.read",\n') == 1
    shutil.copy2(server, server.with_name(f"mcp_server.py.bak-{STAMP}"))
    text = text.replace("TOOLS = {\n", block + "TOOLS = {\n", 1)
    text = text.replace('    "drift_check": {\n        "fn": tool_drift_check,', tools_entry + '    "drift_check": {\n        "fn": tool_drift_check,', 1)
    text = text.replace('    "thread_recall": "tools.read",\n', '    "thread_recall": "tools.read",\n    "verbatim_recall": "tools.read",\n', 1)
    server.write_text(text, encoding="utf-8", newline="\n")
    print("mcp_server.py: tool added (backup mcp_server.py.bak-%s)" % STAMP)

# 3. the hook step
hook = plugin / "hook.sh"
hook_text = hook.read_text(encoding="utf-8")
marker = "# ---- L3b: 原文召回"
if marker in hook_text:
    print("hook.sh: already carries the verbatim step")
else:
    anchor = 'rc=$?\nif [ "$rc" -eq 124 ]; then\n    echo "[nautilus-compass-recall 慢路径超时${_L3_TIMEOUT}s,本轮跳过注入;daemon 后台 re-embed 完成后下轮恢复]"\nfi\n'
    assert hook_text.count(anchor) == 1, "hook.sh shape changed; not patching"
    step = anchor + '''
# ---- L3b: 原文召回(2026-12-06)· 用户定调:compass 是原文存储、用到时召回,不靠记忆碎片 ----
# 从会话原始记录与三类原文缓存(邮件、GitHub 议题、平台函件)里找出说过的原话,带出处。只收覆盖率≥0.6 的命中,免得长提示只沾一个常用词就注入。
# 词法检索、不吃模型、不吃 daemon;20 秒兜底。上面 L3 超时与否都照跑。
if [ -f "$PLUGIN_DIR/ops/verbatim_recall.py" ] && [ -n "${INPUT:-}" ]; then
    VQ=$(printf '%s' "$INPUT" | "$PYTHON" -c 'import json,sys
try:
    print((json.load(sys.stdin).get("prompt") or "")[:160].replace("\\n"," ").replace("\\r"," "))
except Exception:
    pass' 2>/dev/null)
    if [ -n "$VQ" ]; then
        VH=$(timeout 20 "$PYTHON" "$PLUGIN_DIR/ops/verbatim_recall.py" "$VQ" --top 3 --days 90 --min-coverage 0.6 --source all 2>/dev/null | sed -n '3,$p')
        if [ -n "$VH" ]; then
            echo ""
            echo "[nautilus-compass-verbatim · 过去 90 天里说过的原话(带出处,打开核对)]"
            echo "$VH"
        fi
    fi
fi
'''
    shutil.copy2(hook, hook.with_name(f"hook.sh.bak-{STAMP}"))
    hook.write_text(hook_text.replace(anchor, step, 1), encoding="utf-8", newline="\n")
    print("hook.sh: verbatim step added (backup hook.sh.bak-%s)" % STAMP)
