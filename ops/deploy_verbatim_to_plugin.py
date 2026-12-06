"""Deploy the verbatim recall to the plugin checkout that this machine's MCP server and hook actually run.

Steps (all on this machine, all reversible):
  1. copy the verbatim_* modules from the repository into the plugin's ops/;
  2. add the `verbatim_recall` tool to the plugin's mcp_server.py (same three insertions as in the repository);
     on a later run an older tool block is replaced by the repository's current one;
  3. rebuild hook.sh from its backup (the hook as it was before any of this): the original-text recall runs every
     turn; the memory-card recall (slow, bound to the daemon) runs only when the original text had no hit, the
     throttle window is over and the daemon answered. An earlier deployment that merely put the original text
     first is rebuilt too, because its window check and daemon probe still exited the whole hook.
     A card recall killed by the timeout sets the stamp back so the next try comes one minute later, not ten
     (platform letter 243121, 2026-12-06, with a tested patch), and every turn that reaches the card recall leaves
     one line in .cache/hook_outcomes.jsonl.
Backups: <file>.bak-20261206-verbatim next to each file the first time it changes. Prints what it did; safe to re-run
(already-identical pieces are left alone).
Usage: python -I ops/deploy_verbatim_to_plugin.py <repo root> <plugin dir>
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

STAMP = "20261206-verbatim"
MODULES = ("verbatim_recall.py", "verbatim_mail.py", "verbatim_github.py", "verbatim_platform.py", "verbatim_repo.py")
HOOK_BACKUP = f"hook.sh.bak-{STAMP}"

L1_MARK = "# ---- L1: T5 窗内判定"
L2_HEAD = "# ---- L2: daemon 探活"
L3_HEAD = "# ---- L3: 全量 recall ----"
L1_EXIT_OLD = '''                echo "[nautilus-compass-recall 节流窗内·设计如此非故障 · window ${THROTTLE_MIN}min · ${REMAIN}s remain]"
                exit 0
'''
L1_EXIT_NEW = '''                echo "[nautilus-compass-recall 卡片召回在节流窗内·设计如此非故障 · window ${THROTTLE_MIN}min · ${REMAIN}s remain;原文召回照常]"
                CARDS_SKIP=1
'''
L2_EXIT_OLD = "    disown 2>/dev/null\n    exit 0\nfi\n"     # the probe's own exit, kept: it now comes after the original-text recall
CARDS_TIMEOUT_OLD = '''rc=$?
if [ "$rc" -eq 124 ]; then
    echo "[nautilus-compass-recall 慢路径超时${_L3_TIMEOUT}s,本轮跳过注入;daemon 后台 re-embed 完成后下轮恢复]"
fi'''
CARDS_TIMEOUT_NEW = '''rc=$?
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
printf '{"ts":"%s","session":"%s","rc":%s}\\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${SAFE:-anon}" "$rc" >> "$PLUGIN_DIR/.cache/hook_outcomes.jsonl" 2>/dev/null'''
L3_HEAD_NEW = "# ---- L3: 卡片召回(2026-12-06 起:原文召回没有命中、不在节流窗里、守护进程应答,三条都满足才查;卡片只是目录,不是依据) ----"

VERBATIM_BLOCK = '''# ---- L3b: 原文召回(2026-12-06)· 用户定调:compass 是原文存储、用到时召回,不靠记忆碎片 ----
# 每一轮都查,不受下面卡片召回的节流窗影响。从会话原始记录、四类原文缓存(邮件、GitHub 议题、平台函件、
# 仓库自身文档)里找出说过的原话,带出处。只收覆盖率≥0.6 的命中,免得长提示只沾一个常用词就注入。
# 词法检索、不吃模型、不吃 daemon;20 秒兜底。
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
'''
PROBE_IF = 'if [ -z "${VH:-}" ] && [ -z "${CARDS_SKIP:-}" ]; then\n'
CARDS_IF = 'if [ -z "${VH:-}" ] && [ -z "${CARDS_SKIP:-}" ]; then\n'      # reached only past the probe, so the daemon answered
HEADER_NOTES = (
    ("#   L1 窗内(纯内建,零进程,<0.1s): echo 节流标记 exit",
     "#   L1 窗内(纯内建,零进程,<0.1s): echo 节流标记,只跳过卡片召回(原文召回照常)"),
    ("#   L2 窗外: daemon ping 探活(python -c 2s) 不通→提示退出 / 通→ python recall",
     "#   L2 窗外: daemon ping 探活(python -c 2s) 不通→提示退出(原文召回此时已经做完) / 通→ python recall"),
)


def rebuild_hook(old: str) -> str:
    """The hook as it should be, built from the hook as it was before (window check, daemon probe, card recall).
    The daemon probe keeps its exit: it now runs after the original-text recall, so exiting there no longer
    costs anything. Raises ValueError, writing nothing, when the old hook does not have the expected shape."""
    start_l2, start_l3 = old.index(L2_HEAD), old.index(L3_HEAD)
    end_l3 = old.rindex("\nexit 0")
    head, probe, cards = old[:start_l2], old[start_l2:start_l3], old[start_l3:end_l3]
    for label, text, needle in (("window check", head, L1_MARK), ("window check's exit", head, L1_EXIT_OLD),
                                ("daemon probe's exit", probe, L2_EXIT_OLD), ("card recall's timeout branch", cards, CARDS_TIMEOUT_OLD)):
        if text.count(needle) != 1:
            raise ValueError(f"hook.sh: {label} found {text.count(needle)} times, expected exactly 1; nothing written")
    head = head.replace(L1_EXIT_OLD, L1_EXIT_NEW, 1).replace(L1_MARK, 'CARDS_SKIP=""\n\n' + L1_MARK, 1)
    for before, after in HEADER_NOTES:                # the file's own table of contents, kept truthful
        head = head.replace(before, after, 1)
    cards = cards.replace(CARDS_TIMEOUT_OLD, CARDS_TIMEOUT_NEW, 1).replace(L3_HEAD, L3_HEAD_NEW, 1)
    return head + VERBATIM_BLOCK + "\n" + PROBE_IF + probe.rstrip("\n") + "\nfi\n\n" + CARDS_IF + cards + "\nfi\n\nexit 0\n"


def deploy_hook(plugin: Path) -> str:
    """The hook is rebuilt from its backup on every run and compared with what is on disk; it is never taken on
    trust because it "looks like" an earlier product of this script (that shortcut once reported "already the current
    one" for a hook this script would no longer write)."""
    hook = plugin / "hook.sh"
    text = hook.read_text(encoding="utf-8")
    backup = hook.with_name(HOOK_BACKUP)
    base = backup.read_text(encoding="utf-8") if backup.exists() else text
    new = rebuild_hook(base)                          # raises before anything is written when the base lacks the shape
    if not backup.exists():
        shutil.copy2(hook, backup)                    # the hook as it was before any of this, kept once
    if new == text:
        return "hook.sh: already the current one"
    hook.write_text(new, encoding="utf-8", newline="\n")
    return (f"hook.sh: rebuilt from {HOOK_BACKUP} (original text every turn; cards only without a hit, outside the "
            "window and with the daemon answering; a timeout leaves one minute; outcomes logged)")


def copy_modules(repo: Path, plugin: Path) -> None:
    for name in MODULES:
        target = plugin / "ops" / name
        if target.exists() and target.read_bytes() == (repo / "ops" / name).read_bytes():
            print(f"ops/{name}: already identical")
        else:
            shutil.copy2(repo / "ops" / name, target)
            print(f"ops/{name}: copied")


def deploy_tool_block(repo: Path, plugin: Path) -> None:
    """The tool in the plugin's mcp_server.py: the whole block (functions + table entry) is compared with the
    repository's; inserted the first time, an older block replaced on later runs."""
    server = plugin / "mcp_server.py"
    text = server.read_text(encoding="utf-8")
    source = (repo / "mcp_server.py").read_text(encoding="utf-8")
    block_head, block_tail = "_VERBATIM_MODULE = None\n", "\n\nTOOLS = {\n"
    entry_head, entry_tail = '    "verbatim_recall": {\n        "fn": tool_verbatim_recall,', '    "drift_check": {\n        "fn": tool_drift_check,'

    def pieces(code):
        start = code.index(block_head)
        return code[start:code.index(block_tail, start)] + "\n\n", code[code.index(entry_head):code.index(entry_tail)]

    block, entry = pieces(source)
    if "verbatim_recall" not in text:
        assert text.count("TOOLS = {\n") == 1 and text.count(entry_tail) == 1
        assert text.count('    "thread_recall": "tools.read",\n') == 1
        shutil.copy2(server, server.with_name(f"mcp_server.py.bak-{STAMP}"))
        text = text.replace("TOOLS = {\n", block + "TOOLS = {\n", 1)
        text = text.replace(entry_tail, entry + entry_tail, 1)
        text = text.replace('    "thread_recall": "tools.read",\n', '    "thread_recall": "tools.read",\n    "verbatim_recall": "tools.read",\n', 1)
        server.write_text(text, encoding="utf-8", newline="\n")
        print(f"mcp_server.py: tool added (backup mcp_server.py.bak-{STAMP})")
        return
    old_block, old_entry = pieces(text)
    if (old_block, old_entry) == (block, entry):
        print("mcp_server.py: tool block already identical")
        return
    shutil.copy2(server, server.with_name(f"mcp_server.py.bak-{STAMP}-r2"))
    text = text.replace(old_block, block, 1).replace(old_entry, entry, 1)
    assert pieces(text) == (block, entry)
    server.write_text(text, encoding="utf-8", newline="\n")
    print(f"mcp_server.py: tool block replaced (functions {old_block != block}, table entry {old_entry != entry}; "
          f"backup mcp_server.py.bak-{STAMP}-r2)")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    repo, plugin = Path(argv[0]), Path(argv[1])
    copy_modules(repo, plugin)
    deploy_tool_block(repo, plugin)
    print(deploy_hook(plugin))
    return 0


if __name__ == "__main__":
    sys.exit(main())
