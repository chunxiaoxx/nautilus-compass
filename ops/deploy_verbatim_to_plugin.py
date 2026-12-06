"""Deploy the verbatim recall to the plugin checkout that this machine's MCP server and hook actually run.

Steps (all on this machine, all reversible):
  1. copy the verbatim_* modules from the repository into the plugin's ops/;
  2. add the `verbatim_recall` tool to the plugin's mcp_server.py (same three insertions as in the repository);
     on a later run an older tool block is replaced by the repository's current one;
  3. reorder the plugin's hook.sh: the original-text recall runs first, and the memory-card recall (slow, bound to
     the daemon) runs only when the original text has no hit.
Backups: <file>.bak-20261206-verbatim next to each file the first time it changes. Prints what it did; safe to re-run
(already-identical pieces are left alone; an older verbatim-after-cards hook is rebuilt from its backup).
Usage: python -I ops/deploy_verbatim_to_plugin.py <repo root> <plugin dir>
"""
import shutil
import sys
from pathlib import Path

repo, plugin = Path(sys.argv[1]), Path(sys.argv[2])
STAMP = "20261206-verbatim"
MODULES = ("verbatim_recall.py", "verbatim_mail.py", "verbatim_github.py", "verbatim_platform.py", "verbatim_repo.py")

# 1. the modules
for name in MODULES:
    target = plugin / "ops" / name
    if target.exists() and target.read_bytes() == (repo / "ops" / name).read_bytes():
        print(f"ops/{name}: already identical")
    else:
        shutil.copy2(repo / "ops" / name, target)
        print(f"ops/{name}: copied")

# 2. the tool in the plugin's mcp_server.py — the whole block (functions + table entry) is compared with the
#    repository's; the first time it is inserted, later runs replace an older block, so a change on this side travels.
server = plugin / "mcp_server.py"
text = server.read_text(encoding="utf-8")
source = (repo / "mcp_server.py").read_text(encoding="utf-8")
BLOCK_HEAD, BLOCK_TAIL = "_VERBATIM_MODULE = None\n", "\n\nTOOLS = {\n"
ENTRY_HEAD, ENTRY_TAIL = '    "verbatim_recall": {\n        "fn": tool_verbatim_recall,', '    "drift_check": {\n        "fn": tool_drift_check,'


def pieces(code):
    start = code.index(BLOCK_HEAD)
    block = code[start:code.index(BLOCK_TAIL, start)] + "\n\n"
    entry = code[code.index(ENTRY_HEAD):code.index(ENTRY_TAIL)]
    return block, entry


block, entry = pieces(source)
if "verbatim_recall" not in text:
    assert text.count("TOOLS = {\n") == 1 and text.count(ENTRY_TAIL) == 1
    assert text.count('    "thread_recall": "tools.read",\n') == 1
    shutil.copy2(server, server.with_name(f"mcp_server.py.bak-{STAMP}"))
    text = text.replace("TOOLS = {\n", block + "TOOLS = {\n", 1)
    text = text.replace(ENTRY_TAIL, entry + ENTRY_TAIL, 1)
    text = text.replace('    "thread_recall": "tools.read",\n', '    "thread_recall": "tools.read",\n    "verbatim_recall": "tools.read",\n', 1)
    server.write_text(text, encoding="utf-8", newline="\n")
    print("mcp_server.py: tool added (backup mcp_server.py.bak-%s)" % STAMP)
else:
    old_block, old_entry = pieces(text)
    if (old_block, old_entry) == (block, entry):
        print("mcp_server.py: tool block already identical")
    else:
        shutil.copy2(server, server.with_name(f"mcp_server.py.bak-{STAMP}-r2"))
        text = text.replace(old_block, block, 1).replace(old_entry, entry, 1)
        assert pieces(text) == (block, entry)
        server.write_text(text, encoding="utf-8", newline="\n")
        print(f"mcp_server.py: tool block replaced (functions {old_block != block}, table entry {old_entry != entry}; "
              f"backup mcp_server.py.bak-{STAMP}-r2)")

# 3. the hook: original text first; cards only when the original text has no hit
hook = plugin / "hook.sh"
hook_text = hook.read_text(encoding="utf-8")
MARKER = "# ---- L3b: 原文召回"
ORDER = 'if [ -z "${VH:-}" ]; then'
if MARKER in hook_text and ORDER in hook_text:
    print("hook.sh: already carries the verbatim-first order")
else:
    if MARKER in hook_text:                                  # an older deployment (cards first): start again from the backup
        hook_text = hook.with_name(f"hook.sh.bak-{STAMP}").read_text(encoding="utf-8")
    start = hook_text.index("# ---- L3: 全量 recall ----")
    end = hook_text.rindex("\nexit 0")
    cards = hook_text[start:end]
    step = '''# ---- L3b: 原文召回(2026-12-06)· 用户定调:compass 是原文存储、用到时召回,不靠记忆碎片 ----
# 从会话原始记录、四类原文缓存(邮件、GitHub 议题、平台函件、仓库自身文档)里找出说过的原话,带出处。
# 只收覆盖率≥0.6 的命中,免得长提示只沾一个常用词就注入。词法检索、不吃模型、不吃 daemon;20 秒兜底。
VH=""
if [ -f "$PLUGIN_DIR/ops/verbatim_recall.py" ] && [ -n "${INPUT:-}" ]; then
    VQ=$(printf '%s' "$INPUT" | "$PYTHON" -c 'import json,sys
try:
    print((json.load(sys.stdin).get("prompt") or "")[:160].replace("\\n"," ").replace("\\r"," "))
except Exception:
    pass' 2>/dev/null)
    if [ "${#VQ}" -ge 8 ]; then                     # 泛泛的短提示("继续""好的")不查原文,照旧走卡片
        VH=$(timeout 20 "$PYTHON" "$PLUGIN_DIR/ops/verbatim_recall.py" "$VQ" --top 3 --days 90 --min-coverage 0.6 --source all 2>/dev/null | sed -n '3,$p')
        if [ -n "$VH" ]; then
            echo "[nautilus-compass-verbatim · 过去 90 天里说过的原话(带出处,打开核对)]"
            echo "$VH"
        fi
    fi
fi

# ---- L3: 卡片召回(2026-12-06 起:原文召回没有命中时才查;卡片只是目录,不是依据) ----
if [ -z "${VH:-}" ]; then
'''
    hook.write_text(hook_text[:start] + step + cards + "\nfi\n\nexit 0\n", encoding="utf-8", newline="\n")
    print("hook.sh: verbatim-first order written (backup hook.sh.bak-%s)" % STAMP)
