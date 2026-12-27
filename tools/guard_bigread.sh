#!/usr/bin/env bash
# 守卫②(bigread 闸)的启动壳(2026-12-27)。
#
# 此前 .claude/settings.json 的 PreToolUse 钩子写死了 Mac 的解释器与脚本的绝对路径:笔记本上每次工具调用都以 127 失败
# (非阻断,工具照常跑),守卫在笔记本上从未生效。壳在哪个检出里,就用那个检出旁边的解释器;没有 venv 就用 PATH 上的
# python3;都没有就放行。任何情况下退出码都是 0、不出声——守卫拉不起来,不能拦住人家干活。
# 钩子命令(在 .claude/settings.json 里):
#   bash "${CLAUDE_PROJECT_DIR:-}/tools/guard_bigread.sh" 2>/dev/null || bash "${CLAUDE_PLUGIN_ROOT:-}/tools/guard_bigread.sh" 2>/dev/null || true
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd 2>/dev/null)" || exit 0
[ -n "$here" ] && [ -f "$here/guard_bigread.py" ] || exit 0
for py in "$here/../.venv/bin/python" "$here/../.venv/Scripts/python.exe" \
          "$HOME/Projects/nautilus-compass/.venv/bin/python" "$HOME/Projects/nautilus-compass/.venv/Scripts/python.exe"; do
  if [ -x "$py" ]; then
    "$py" "$here/guard_bigread.py" 2>/dev/null
    exit 0
  fi
done
if command -v python3 >/dev/null 2>&1 && python3 -c 'import json' >/dev/null 2>&1; then
  python3 "$here/guard_bigread.py" 2>/dev/null
fi
exit 0
