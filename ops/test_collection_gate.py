#!/usr/bin/env python3
"""测试收集门:每个测试模块都必须能导入;已知失败登记在基线里,只对新增失败变红(2026-11-30)。

为什么要有这道门:CI 只跑一份写死的测试清单,清单外的模块导入失败时 CI 照样绿——
tests/test_lifecycle_fuse.py 自 10/30 起导入即失败,约四周没人知道。
为什么不直接跑 `pytest --collect-only`:遇到"导入时 sys.exit"的模块,整个收集会半途终止
(11/28 CI 实证:compass_http_v09 缺 fastapi 时在导入处退出,后面的模块全没查)。

做法:
  · 照 pytest 默认的 prepend 导入规则给测试文件分组(见 plan_modules),保证"这里能导入"
    与"pytest 能收集"是同一回事。
  · 每组在一个子进程里按顺序导入;哪个模块让进程结束(抛异常、sys.exit、崩溃),只记它一个失败,
    换新进程从下一个模块继续。
  · 已知失败登记在 tests/collection_known_errors.txt,一行一条:
        <模块路径> [平台标记,可省] <原因>
    平台标记取 win / darwin / linux,写了就只在该平台算"已登记"。

退出码:0 = 没有新增失败;1 = 有基线之外的导入失败(逐条列出);2 = 门自身出错。

用法:python ops/test_collection_gate.py [--root <仓根>]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PLATFORMS = {"win32": "win", "darwin": "darwin", "linux": "linux"}
BASELINE_NAME = "collection_known_errors.txt"

# 子进程里的导入器。参数:basedir、tools 目录、随后是模块名。标记行用于判断进程死在了哪个模块上。
# 模块级的 pytest.skip(..., allow_module_level=True) 靠抛 Skipped 异常实现,pytest 收集时记为"跳过";
# 这里也照此处理,不算导入失败。
RUNNER = """\
import importlib, sys
sys.path[0:0] = [sys.argv[1], sys.argv[2]]
for name in sys.argv[3:]:
    print("@@MODULE", name, flush=True)
    try:
        importlib.import_module(name)
    except BaseException as error:
        import pytest
        if not isinstance(error, pytest.skip.Exception):
            raise
        print("@@SKIP", name, flush=True)
        continue
    print("@@OK", name, flush=True)
"""


def platform() -> str:
    return PLATFORMS.get(sys.platform, sys.platform)


def plan_modules(root: Path) -> dict:
    """{basedir: [(模块点分名, 相对仓根路径), ...]}。

    从文件所在目录往上走,第一个没有 __init__.py 的目录(或仓根)就是 basedir——与 pytest 的
    prepend 导入模式一致:tests/ 有 __init__.py 的按包导入(tests.test_x),没有的子目录各自
    当 basedir、按顶层模块名导入。
    """
    plan: dict = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        base = path.parent
        while base != root and (base / "__init__.py").exists():
            base = base.parent
        name = ".".join(path.with_suffix("").relative_to(base).parts)
        plan.setdefault(str(base), []).append((name, path.relative_to(root).as_posix()))
    return plan


def _reason(stderr: str, returncode: int) -> str:
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1][:200] if lines else f"process exited with code {returncode} (no stderr)"


def probe_group(python, root, basedir, names, timeout=900):
    """在隔离子进程里按顺序导入一组模块。

    返回 ([(模块名, 原因)], 成功导入的个数)。模块名 <runner> 表示进程在导入第一个模块之前就没了,
    那是门自身的问题。
    """
    failures, done, queue = [], 0, list(names)
    while queue:
        proc = subprocess.run([python, "-c", RUNNER, basedir, str(Path(root) / "tools"), *queue],
                              cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        finished = [line.split(" ", 2)[1] for line in proc.stdout.splitlines()
                    if line.startswith("@@OK ") or line.startswith("@@SKIP ")]
        if proc.returncode == 0 and len(finished) == len(queue):
            return failures, done + len(queue)
        bad = next((name for name in queue if name not in finished), None)
        if bad is None:
            failures.append(("<runner>", _reason(proc.stderr, proc.returncode)))
            return failures, done
        failures.append((bad, _reason(proc.stderr, proc.returncode)))
        done += queue.index(bad)
        queue = queue[queue.index(bad) + 1:]
    return failures, done


def load_baseline(path):
    """读基线 → [(模块路径, 平台标记或 None, 原因)]。平台标记不认识就报错,避免写错后静默失效。"""
    entries = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        module_path, _, rest = line.partition(" ")
        tag = None
        rest = rest.strip()
        if rest.startswith("["):
            close = rest.find("]")
            tag = rest[1:close] if close > 0 else "?"
            if tag not in PLATFORMS.values():
                raise ValueError(f"unknown platform tag {tag!r} in {path}: {line}")
            rest = rest[close + 1:].strip()
        entries.append((module_path, tag, rest))
    return entries


def evaluate(failures, baseline, platform):
    """把失败分成三类:新增(没在本平台登记)、已登记、以及登记了却不再失败的基线条目。"""
    expected = {path for path, tag, _ in baseline if tag in (None, platform)}
    new = {path: reason for path, reason in failures.items() if path not in expected}
    known = {path: reason for path, reason in failures.items() if path in expected}
    stale = sorted(expected - set(failures))
    return new, known, stale


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Test collection gate with a known-failure baseline")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    failures, total = {}, 0
    for basedir, mods in sorted(plan_modules(root).items()):
        found, done = probe_group(sys.executable, root, basedir, [name for name, _ in mods])
        total += done + len(found)
        rel_of = dict(mods)
        for name, reason in found:
            failures[rel_of.get(name, name)] = reason
    baseline = load_baseline(root / "tests" / BASELINE_NAME)
    new, known, stale = evaluate(failures, baseline, platform())
    print(f"test collection gate · platform={platform()} · modules={total} · ok={total - len(failures)}")
    print(f"new failures ({len(new)}):")
    for path, reason in sorted(new.items()):
        print(f"  {path} · {reason}")
    print(f"known failures, registered in tests/{BASELINE_NAME} ({len(known)}):")
    for path, reason in sorted(known.items()):
        print(f"  {path} · {reason}")
    print(f"stale baseline entries, importing fine now — delete these lines ({len(stale)}):")
    for path in stale:
        print(f"  {path}")
    print(json.dumps({"platform": platform(), "modules": total, "ok": total - len(failures),
                      "new": sorted(new), "known": sorted(known), "stale": stale}, ensure_ascii=False))
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
