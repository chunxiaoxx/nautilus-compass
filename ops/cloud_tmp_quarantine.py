#!/usr/bin/env python3
"""云机 /tmp 里久未改动的条目挪到数据盘隔离区(2026-12-24)。

[背景] 云机系统盘 178G 用到 88%。/tmp 占 22.5G、6118 个顶层条目,其中 14 天以上没动过的有 4,516 个、8.8G;/tmp 没有
按时间清理的规则,各框的实验残留只增不减。
[规矩] 用户 2026-12-24 定:云机上的清理只做可撤销的挪动,不删别的框的任何东西。这里只挪,清单留在隔离区,
要恢复就按清单挪回去;30 天无人认领的另行处理。

不挪的:别的用户名下的;系统自己的目录(systemd 私有 tmp、snap、点开头的);任何进程正在用的(工作目录、可执行文件、
打开的文件、命令行、内存映射里出现);单元文件、cron、tmpfiles、fstab、容器挂载里点名的;下面有挂载点的;里面有
套接字、管道、设备的;期限内任何一层有改动的;隔离区里已经有同名的。

用法(云机 ~/nautilus-compass 里,先出计划再执行):
  sudo -n bash ops/cloud_tmp_references.sh /tmp/compass-q     # 只读:收集"正在使用、被引用"的顶层名字
  python3 ops/cloud_tmp_quarantine.py --refs /tmp/compass-q            # 只出计划,不动
  python3 ops/cloud_tmp_quarantine.py --refs /tmp/compass-q --apply    # 按计划挪,写 MOVED.tsv
退出码 0=完成,2=有挪不动的(它们原地不动,清单里标着 FAILED)。只写隔离区目录。
"""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
import time
from collections import Counter
from pathlib import Path

DAY = 86400
PROTECTED_PREFIXES = ("systemd-private-", "snap-private-tmp", ".")
REF_KINDS = ("used", "referenced", "mounts", "sockets")
HEADER = "# name\tkb\tnewest_mtime\tverdict\t(moved from /tmp by ops/cloud_tmp_quarantine.py; move back to undo)"


def top_names(paths) -> set[str]:
    """/tmp/a/b → a. Anything not directly under /tmp is dropped."""
    names = set()
    for path in paths:
        parts = Path(path).parts
        if len(parts) >= 3 and parts[1] == "tmp":
            names.add(parts[2])
    return names


def scan_tree(path: Path) -> tuple[float, int, bool]:
    """(newest mtime anywhere, bytes of regular files, holds something that is neither file nor directory)."""
    newest, size, special = 0.0, 0, False
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            info = current.lstat()
            children = list(os.scandir(current)) if stat.S_ISDIR(info.st_mode) else []
        except OSError:
            return time.time(), size, True                 # cannot look inside: leave it alone
        newest = max(newest, info.st_mtime)
        if stat.S_ISDIR(info.st_mode):
            stack += [Path(child.path) for child in children]
        elif stat.S_ISREG(info.st_mode):
            size += info.st_size
        elif not stat.S_ISLNK(info.st_mode):
            special = True                                 # socket, pipe, device
    return newest, size, special


def plan(src: Path, dest: Path, cutoff: float, refs: dict, owner=None) -> list[dict]:
    """One row per top-level entry: 'move', or the reason it stays. Cheap reasons are checked before walking a tree."""
    rows = []
    for entry in sorted(os.scandir(src), key=lambda item: item.name):
        row = {"name": entry.name, "verdict": "move", "kb": 0}
        try:
            info = entry.stat(follow_symlinks=False)
            is_dir, is_file = entry.is_dir(follow_symlinks=False), entry.is_file(follow_symlinks=False)
            if entry.name.startswith(PROTECTED_PREFIXES):
                row["verdict"] = "system directory"
            elif any(char.isspace() for char in entry.name):
                row["verdict"] = "name has whitespace in it (the use scan cannot see those)"
            elif any(tag in entry.name.lower() for tag in ("state", ".pid", ".lock", ".sock")):
                row["verdict"] = "looks like state a program may read later (state/pid/lock/sock in the name)"
            elif owner is not None and info.st_uid != owner:
                row["verdict"] = "another user's"
            elif entry.name in refs.get("used", ()):
                row["verdict"] = "in use by a running process"
            elif entry.name in refs.get("referenced", ()):
                row["verdict"] = "named in a unit, cron, mount or container config"
            elif entry.name in refs.get("mounts", ()):
                row["verdict"] = "holds a mount point"
            elif entry.name in refs.get("sockets", ()):
                row["verdict"] = "holds a live socket"
            elif not (is_dir or is_file):
                row["verdict"] = "not a file or directory"
            elif os.path.lexists(dest / entry.name):
                row["verdict"] = "already in quarantine"
            else:
                newest, size, special = scan_tree(Path(entry.path))
                if special:
                    row["verdict"] = "holds a socket, pipe or device (or cannot be read)"
                elif newest > cutoff:
                    row["verdict"] = "changed recently"
                else:
                    row.update(kb=(size + 1023) // 1024, newest=newest)
        except OSError as exc:
            row["verdict"] = f"unreadable: {type(exc).__name__}"
        rows.append(row)
    return rows


def apply(rows: list[dict], src: Path, dest: Path) -> list[dict]:
    """Move every row still marked 'move'. Never overwrites: shutil.move would put it inside a same-named folder."""
    dest.mkdir(parents=True, exist_ok=True)
    done = []
    for row in rows:
        if row["verdict"] != "move":
            continue
        try:
            if os.path.lexists(dest / row["name"]):
                raise FileExistsError(row["name"])
            shutil.move(str(src / row["name"]), str(dest / row["name"]))
            row["verdict"] = "moved"
        except (OSError, shutil.Error) as exc:
            row["verdict"] = f"FAILED to move: {type(exc).__name__}"
        done.append(row)
    write_log(dest, "MOVED.tsv", [row for row in done if row["verdict"] == "moved"])
    return done


def write_log(dest: Path, name: str, rows: list[dict]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / name
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        if not path.exists() or path.stat().st_size == 0:
            handle.write(HEADER + "\n")
        for row in rows:
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(row.get("newest", 0)))
            handle.write(f"{row['name']}\t{row.get('kb', 0)}\t{stamp}\t{row['verdict']}\n")


def load_refs(folder: str | None) -> dict:
    refs = {}
    if not folder:
        return refs
    for kind in REF_KINDS:
        try:
            refs[kind] = {line.strip() for line in (Path(folder) / f"{kind}.txt").read_text(encoding="utf-8").splitlines() if line.strip()}
        except OSError:
            refs[kind] = set()                              # the scan did not produce this file: nothing is known, nothing is assumed
    return refs


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Move old /tmp entries into a quarantine folder. Moves only; never deletes.")
    parser.add_argument("--src", default="/tmp")
    parser.add_argument("--dest", default="/data/quarantine/tmp-20261224")
    parser.add_argument("--days", type=float, default=14)
    parser.add_argument("--refs", help="folder written by ops/cloud_tmp_references.sh")
    parser.add_argument("--owner", type=int, default=getattr(os, "getuid", lambda: None)())
    parser.add_argument("--apply", action="store_true", help="actually move; without it only the plan is written")
    args = parser.parse_args(argv)
    src, dest = Path(args.src), Path(args.dest)
    rows = plan(src, dest, time.time() - args.days * DAY, load_refs(args.refs), owner=args.owner)
    moving = [row for row in rows if row["verdict"] == "move"]
    print(f"entries={len(rows)} movable={len(moving)} movable_gb={sum(row['kb'] for row in moving) / 1048576:.1f}")
    for verdict, count in sorted(Counter(row["verdict"] for row in rows).items()):
        print(f"  {count:5d}  {verdict}")
    for row in sorted(moving, key=lambda item: -item["kb"])[:10]:
        print(f"  {row['kb'] / 1048576:6.2f} GB  {row['name']}")
    write_log(dest, "plan-" + time.strftime("%Y%m%dT%H%M%S") + ".tsv", rows)
    if not args.apply:
        return 0
    done = apply(rows, src, dest)
    failed = [row for row in done if row["verdict"] != "moved"]
    print(f"moved={len(done) - len(failed)} failed={len(failed)}")
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
