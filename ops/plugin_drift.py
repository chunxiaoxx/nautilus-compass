#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""插件目录里实际在跑的文件,是不是就是仓库里的这一份。(需求 R32:常驻代码只有一份来源)

用法:
  python -I ops/plugin_drift.py            # 逐个比对,全一致退出码 0;有不一致或缺失的,逐个列出,退出码 1
  python -I ops/plugin_drift.py <插件目录>  # 换一个目录比

比的是内容,行尾不算:两个都是 Windows 上的检出,同一个提交在新旧两个目录里一个 CRLF 一个 LF 是常事(12/8 切换当天
就有三个脚本如此)。行尾要紧的文件(bash 跑的脚本)由 .gitattributes 固定成 LF,那边保证;这里只回答"跑的是不是
同一份内容"。审计席登记表里"插件与仓库逐文件一致"那一行跑的就是这个。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = Path.home() / ".claude" / "plugins" / "nautilus-compass"

# 插件在本机实际运行的文件:钩子、守护进程、MCP 服务、各入口脚本、原文召回模块、安装脚本。
RUNNING_FILES = (
    "hook.sh", "daemon.py", "mcp_server.py", "recall.py", "cli.py",
    "session_writer.py", "session_search.py", "drift_history.py", "feedback.py",
    "stop_hook.py", "mid_session_hook.py", "compass_hud_wrapper.py", "ops/compass_hud_probe.py", "__init__.py",
    "daemon_start.sh", "daemon_stop.sh", "install.sh", "watch_daemon.cmd",
    "ops/verbatim_recall.py", "ops/verbatim_mail.py", "ops/verbatim_github.py",
    "ops/verbatim_platform.py", "ops/verbatim_repo.py",
)


def _same(a: Path, b: Path) -> bool:
    return a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def drift(repo: Path = ROOT, plugin: Path = PLUGIN) -> list[str]:
    """每个对不上的文件一行说明;空表就是逐文件一致(行尾不计)。"""
    problems = []
    for name in RUNNING_FILES:
        here, there = repo / name, plugin / name
        if not there.is_file():
            problems.append(f"{name}: 插件目录里没有")
        elif not here.is_file():
            problems.append(f"{name}: 仓库里没有")
        elif not _same(here, there):
            problems.append(f"{name}: 内容不同")
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    plugin = Path(argv[0]).expanduser() if argv else PLUGIN
    problems = drift(ROOT, plugin)
    if problems:
        for line in problems:
            print(line)
        print(f"{len(problems)} 个文件与仓库对不上({plugin})")
        return 1
    print(f"插件目录的 {len(RUNNING_FILES)} 个运行文件与仓库逐个一致({plugin})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
