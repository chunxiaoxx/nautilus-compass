"""tools/guard_bigread.sh — 守卫②(bigread 闸)的启动壳,与 guard_bigread.py 本身(2026-12-27)。

此前 .claude/settings.json 的 PreToolUse 钩子写死了 Mac 的解释器与脚本的绝对路径:笔记本上每次工具调用都以 127 失败
(非阻断,工具照常跑),守卫在笔记本上从未生效;一轮被中断时界面还把积压的失败成批列出。
壳要守住:哪台机器、哪份检出、有没有 venv,都能把守卫拉起来;拉不起来就放行,并且不出声(退出码 0、无输出)。
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "tools" / "guard_bigread.sh"
GUARD = REPO / "tools" / "guard_bigread.py"


def posix(path):
    return str(path).replace("\\", "/")


def without_locale_noise(text):
    return "\n".join(line for line in text.splitlines() if "setlocale" not in line)   # Git Bash on Windows warns about LC_ALL


def hook_command():
    settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


def run(command, payload, **env):
    full = dict(os.environ, **env)
    full.pop("CLAUDE_PLUGIN_ROOT", None)
    return subprocess.run(["bash", "-c", command], input=payload, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=90, env=full)


def read_of(path, **tool_input):
    return json.dumps({"tool_name": "Read", "tool_input": dict(file_path=posix(path), **tool_input)}, ensure_ascii=False)


@pytest.fixture
def bash():
    if shutil.which("bash") is None:
        pytest.skip("bash is not available on this machine")
    return True


def test_a_whole_read_of_a_big_file_is_denied_with_advice_to_read_in_chunks(tmp_path, bash):
    big = tmp_path / "big.log"
    big.write_bytes(b"x" * 200 * 1024)
    done = run(hook_command(), read_of(big), CLAUDE_PROJECT_DIR=posix(REPO))
    decision = json.loads(done.stdout)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny" and "offset/limit" in decision["permissionDecisionReason"]
    assert done.returncode == 0 and without_locale_noise(done.stderr) == ""


def test_everything_else_passes_quietly(tmp_path, bash):
    big = tmp_path / "big.log"
    big.write_bytes(b"x" * 200 * 1024)
    small = tmp_path / "small.txt"
    small.write_text("hi", encoding="utf-8")
    for payload in (read_of(big, limit=400), read_of(big, offset=10), read_of(small), read_of(tmp_path / "missing.txt"),
                    json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}), "not json at all"):
        done = run(hook_command(), payload, CLAUDE_PROJECT_DIR=posix(REPO))
        assert done.returncode == 0 and done.stdout == "" and without_locale_noise(done.stderr) == "", payload


def test_when_no_checkout_holds_the_guard_it_stays_silent(tmp_path, bash):
    done = run(hook_command(), read_of(tmp_path / "x.txt"), CLAUDE_PROJECT_DIR=posix(tmp_path / "elsewhere"))
    assert done.returncode == 0 and done.stdout == "" and without_locale_noise(done.stderr) == ""


def test_the_hook_command_names_no_machine():
    command = hook_command()
    assert "/Users/" not in command and "C:/" not in command and "chunxiao" not in command
    assert command.count("guard_bigread.sh") == 2 and command.rstrip().endswith("|| true")


def test_the_guard_takes_utf8_in_and_puts_utf8_out(tmp_path):
    """The hook gets UTF-8 from the harness; a piped stdin on Chinese Windows defaults to the GBK console code page."""
    big = tmp_path / "大文件.log"
    big.write_bytes(b"x" * 200 * 1024)
    done = subprocess.run([sys.executable, posix(GUARD)], input=read_of(big).encode("utf-8"), capture_output=True, timeout=60)
    text = done.stdout.decode("utf-8")
    assert done.returncode == 0 and '"deny"' in text and "大文件.log" in text


def test_the_wrapper_is_kept_lf_by_the_repository():
    assert b"\r" not in WRAPPER.read_bytes()
    assert "tools/guard_bigread.sh text eol=lf" in (REPO / ".gitattributes").read_text(encoding="utf-8")
