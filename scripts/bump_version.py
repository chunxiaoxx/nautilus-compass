#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把发布版本号一次写进所有带着它的地方,或只核对。

带着版本号的就是 tests/test_version_sync.py 锁的那十处。此前靠手改,发一次版要改十处,
12/6 清点时发现其中五处停在了旧版本没人知道。

用法:
  python scripts/bump_version.py 3.3.3      # 从 pyproject 现在的版本改成 3.3.3,十处一起改
  python scripts/bump_version.py --check    # 只核对十处是否一致;不一致的逐个列出,退出码 1

只替换"等于当前版本号"的那几处;别处长得像版本号的字符串(对比表里别家的版本、注册表清单里工具自己的版本)不动。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (文件, 只认这一处的样式, 正则旗标)。
SITES = (
    ("pyproject.toml", r'^version = "([^"]+)"', re.M),
    ("package.json", r'"version": "([^"]+)"', 0),
    (".claude-plugin/plugin.json", r'"version": "([^"]+)"', 0),
    ("npm/package.json", r'"version": "([^"]+)"', 0),
    ("server.json", r'"version": "([^"]+)"', 0),            # 清单里另有一个工具自己的版本号,见 _release_versions
    ("__init__.py", r'^__version__ = "([^"]+)"', re.M),
    ("mcp_server.py", r'^SERVER_VERSION = "([^"]+)"', re.M),
    ("compass_http_v09.py", r'^SERVER_VERSION = "([^"]+)"', re.M),
    ("compass_http.py", r'^SERVER_VERSION = "([^"]+)"', re.M),
    ("Dockerfile", r'org\.opencontainers\.image\.version="([^"]+)"', 0),
)


def _read(root: Path, name: str) -> str:
    return (root / name).read_bytes().decode("utf-8")       # bytes in, bytes out: the file keeps its own line endings


def _release_versions(root: Path, name: str, pattern: str, flags: int) -> list[str]:
    """这个文件里属于"发布版本号"的那几处。注册表清单按结构读:顶层与每个包的版本是,
    `_meta` 里工具自己的版本不是。"""
    if name == "server.json":
        try:
            data = json.loads(_read(root, name))
        except ValueError:
            return []
        return [data.get("version", "")] + [package.get("version", "") for package in data.get("packages", [])]
    return re.findall(pattern, _read(root, name), flags)


def _versions(root: Path) -> list[tuple[str, list[str]]]:
    """(文件, 这个文件里每一处现在写的版本号)。"""
    return [(name, _release_versions(root, name, pattern, flags)) for name, pattern, flags in SITES]


def check(root: Path = ROOT) -> list[str]:
    """不一致的地方,每处一行;空表表示十处一致。缺文件或某一处找不到也算不一致。"""
    current = _versions(root)[0][1]
    expected = current[0] if current else None
    problems = []
    for name, versions in _versions(root):
        if not versions:
            problems.append(f"{name}: 找不到版本号这一处")
        for version in versions:
            if version != expected:
                problems.append(f"{name}: {version}")
    return problems


def set_version(new: str, root: Path = ROOT) -> list[str]:
    """把等于当前版本号的每一处改成 new;返回改动过的文件。"""
    current = _versions(root)[0][1]
    if not current:
        raise SystemExit("pyproject.toml 里找不到 version = \"...\" 这一行")
    old = current[0]
    changed = []
    for name, pattern, flags in SITES:
        path = root / name
        text = _read(root, name)

        def swap(match: re.Match) -> str:
            return match.group(0).replace(match.group(1), new, 1) if match.group(1) == old else match.group(0)

        updated = re.sub(pattern, swap, text, flags=flags)
        if updated != text:
            path.write_bytes(updated.encode("utf-8"))
            changed.append(name)
    return changed


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--check"]:
        problems = check()
        for line in problems:
            print(line)
        if not problems:
            print(f"十处一致,都是 {_versions(ROOT)[0][1][0]}")
        return 1 if problems else 0
    if len(argv) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+([-.\w]*)", argv[0]):
        print(__doc__, file=sys.stderr)
        return 2
    changed = set_version(argv[0])
    print(f"{argv[0]} 写进了 {len(changed)} 个文件: {', '.join(changed)}")
    problems = check()
    for line in problems:
        print("仍不一致:", line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
