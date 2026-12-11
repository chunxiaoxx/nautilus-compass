"""云端常驻服务的"重启后还起得起来"体检(2026-12-11 事故件,R32 配套)。

[实测] 背景:12/10 云机 ubuntu 的 Python 用户站点目录(~/.local/lib/python3.10/site-packages)被整棵删除,
按另一份依赖清单重装,compass 独有的四个包(mcp、psutil、rank_bm25、inotify_simple)不在那份清单里。
三个在跑的服务(嵌入守护进程、8097、9877)靠内存里的旧包照常应答,端口探活全是绿的;一旦重启就起不来。
同一天 8770 网关补位的一个 worker 恰在目录不存在时启动,导入路径里没有用户站点,登录 39 小时里
598 次回 500。

做法:对 /etc/systemd/system/compass*.service 与 crontab 里的每个 Python 入口,沿本仓模块的导入图
(函数内的惰性导入也算)收集第三方包名,在全新的解释器里逐个定位(默认,几秒)或真导入(--import,较慢)。
被 try/except ImportError 兜住的算可选导入:列出来,不计入缺口。只读,不启动、不重启任何服务。

用法(云机 ~/nautilus-compass 里):python3 ops/cloud_import_health.py [--import]
最后一行固定为 `RESULT ok entries=<n> problems=<k>`、`RESULT BROKEN …` 或 `RESULT NO-ENTRIES`,
审计席登记表那一行按字面比。它只回答"依赖在当前环境找得到";--import 多回答"导得进"。
两者都不替代一次真实的冷启动。
"""
from __future__ import annotations

import ast
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNIT_DIR = Path("/etc/systemd/system")
SEARCH_SUBDIRS = ("", "ops", "tools")
MAX_FILES = 600
PROBE_TIMEOUT_S = 45

PROBE = '''
import importlib, importlib.util, sys
sys.path[:0] = __SEARCH__
for name in __NAMES__:
    try:
        spec = importlib.util.find_spec(name)
        if spec is None:
            print(name, "MISSING")
        else:
            if __IMPORT__:
                importlib.import_module(name)
            print(name, "ok")
    except BaseException as exc:
        print(name, "IMPORT-FAIL " + type(exc).__name__ + ": " + str(exc)[:80])
'''


def _logical_lines(text: str) -> list[str]:
    return text.replace("\\\n", " ").splitlines()


def _python_target(cmd: list[str]) -> str | None:
    """The script path, or the dotted module name turned into a file path, that a command line runs."""
    scripts = [c for c in cmd if c.endswith(".py")]
    if scripts:
        return scripts[0]
    if "-m" in cmd and cmd.index("-m") + 1 < len(cmd):
        i = cmd.index("-m")
        target = cmd[i + 1] if cmd[i + 1] != "uvicorn" else cmd[i + 2].split(":")[0]
        return target.replace(".", "/") + ".py"
    for i, c in enumerate(cmd[:-1]):
        if Path(c).name == "uvicorn" and ":" in cmd[i + 1]:
            return cmd[i + 1].split(":")[0].replace(".", "/") + ".py"
    return None


def entry_from_unit(text: str, root: Path) -> tuple[Path, Path] | None:
    """(入口文件, 工作目录)。单元不是直接跑 Python 的(shell 包装之类)就返回 None。"""
    wd = next((Path(line.split("=", 1)[1]) for line in _logical_lines(text) if line.startswith("WorkingDirectory=")), root)
    for line in _logical_lines(text):
        if not line.startswith("ExecStart="):
            continue
        cmd = shlex.split(line.split("=", 1)[1])
        target = _python_target(cmd)
        if target is None:
            continue
        path = Path(target)
        return (path if path.is_absolute() or target.startswith("/") else wd / path), wd
    return None


def cron_entries(cron_text: str, root: Path) -> dict[str, Path]:
    """Every Python file a non-comment crontab line names."""
    out: dict[str, Path] = {}
    for line in cron_text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for tok in re.findall(r"[^\s;|&]+\.py\b", line):
            path = Path(tok)
            out[f"crontab: {path.name}"] = path if path.is_absolute() or tok.startswith("/") else root / path
    return out


def _read_crontab() -> str:
    try:
        done = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


def discover(root: Path = ROOT, unit_dir: Path = UNIT_DIR, cron_text: str | None = None) -> dict[str, tuple[Path, Path]]:
    """Everything scheduled on this machine that runs our Python: label -> (entry file, working directory)."""
    found: dict[str, tuple[Path, Path]] = {}
    for unit in sorted(Path(unit_dir).glob("compass*.service")) if Path(unit_dir).is_dir() else []:
        if ".bak" in unit.name:
            continue
        hit = entry_from_unit(unit.read_text(encoding="utf-8", errors="replace"), root)
        if hit:
            found[unit.name] = hit
    if cron_text is None:
        cron_text = _read_crontab()
    found.update({label: (path, root) for label, path in cron_entries(cron_text, root).items()})
    return found


def _imports(node: ast.AST, cur: Path) -> list[tuple[str, Path, bool]]:
    """(点分包名, 相对导入的基准目录, 是不是相对导入)。"""
    if isinstance(node, ast.Import):
        return [(a.name, cur, False) for a in node.names]
    if isinstance(node, ast.ImportFrom):
        base = cur
        for _ in range(node.level - 1):
            base = base.parent
        if node.module:
            # `from pkg import mod` runs pkg/__init__.py and then pkg/mod.py: both are ours to walk.
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names if a.name != "*"]
            return [(name, base, bool(node.level)) for name in names]
        return [(a.name, base, True) for a in node.names]
    return []


def _module_file(name: str, dirs: list[Path]) -> Path | None:
    """Where a dotted name lives among our own files: a module, a package, or a directory without __init__.py."""
    parts = name.split(".")
    for d in dirs:
        mod = d.joinpath(*parts).with_suffix(".py")
        if mod.is_file():
            return mod
        pkg = d.joinpath(*parts, "__init__.py")
        if pkg.is_file():
            return pkg
        if d.joinpath(*parts).is_dir():
            return d.joinpath(*parts)
    return None


def _guarded_imports(tree: ast.AST) -> set[ast.AST]:
    """Import statements that sit inside a try whose handler catches ImportError (or anything)."""
    caught: set[ast.AST] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        broad = [h for h in node.handlers if h.type is None or isinstance(h.type, ast.Name)
                 and h.type.id in {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}]
        if broad:
            caught |= {sub for stmt in node.body for sub in ast.walk(stmt) if isinstance(sub, (ast.Import, ast.ImportFrom))}
    return caught


def walk(entry: Path, search: list[Path]) -> tuple[list[Path], set[str], set[str]]:
    """The entry's own files, the third-party top-level packages they need, and the ones only tried optionally."""
    seen: set[Path] = set()
    third: set[str] = set()
    optional: set[str] = set()
    stack = [(entry, entry.parent)]
    while stack and len(seen) < MAX_FILES:
        path, cur = stack.pop()
        if path in seen or path.suffix != ".py":
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError) as exc:
            third.add(f"<unreadable {path.name}: {type(exc).__name__}>")
            continue
        guarded = _guarded_imports(tree)
        for node in ast.walk(tree):
            for name, base, relative in _imports(node, cur):
                top = name.split(".")[0]
                local = _module_file(name, [base, *search])
                if local:
                    stack.append((local, local.parent))
                elif not relative and top not in sys.stdlib_module_names:
                    (optional if node in guarded else third).add(top)
    return sorted(seen), third, optional


def locate(names: list[str], search: list[Path], do_import: bool = False) -> dict[str, str]:
    """package -> ok / MISSING / IMPORT-FAIL ..., asked of a fresh interpreter."""
    names = sorted(set(names))
    if not names:
        return {}
    code = (PROBE.replace("__SEARCH__", repr([str(p) for p in search]))
                .replace("__NAMES__", repr(names)).replace("__IMPORT__", repr(do_import)))
    try:
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=PROBE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return {n: "TIMEOUT" for n in names}
    out: dict[str, str] = {}
    for line in done.stdout.splitlines():
        name, _, status = line.partition(" ")
        if name in names and status:
            out[name] = status.strip()
    return {n: out.get(n, f"NO RESULT (rc={done.returncode}) {done.stderr[-120:]}") for n in names}


def report(entries: dict[str, tuple[Path, Path]], do_import: bool = False) -> list[str]:
    """One line per entry, then the RESULT line the audit seat reads."""
    graphs, search = [], []
    for entry, wd in entries.values():
        dirs = list(dict.fromkeys([wd, ROOT] + [ROOT / sub for sub in SEARCH_SUBDIRS if sub]))
        search += [str(d) for d in dirs]
        graphs.append(walk(entry, dirs) if entry.is_file() else ([], set(), set()))
    search = list(dict.fromkeys(search))
    located = locate(sorted({n for _, third, _ in graphs for n in third} | {n for _, _, opt in graphs for n in opt}),
                     [Path(p) for p in search], do_import)
    lines, problems = [], 0
    for (label, (entry, _)), (files, third, optional) in zip(entries.items(), graphs):
        bad = [f"{n}={located.get(n, '?')}" for n in sorted(third) if located.get(n) != "ok"]
        soft = [f"{n}={located.get(n, '?')}" for n in sorted(optional) if located.get(n) != "ok"]
        problems += len(bad)
        if not entry.is_file():
            lines.append(f"{label}: 入口不在磁盘上 {entry}")
            problems += 1
            continue
        lines.append(f"{label}: {len(files)} local files, {len(third)} third-party imports"
                     + ("" if not bad else f" -> {', '.join(bad)}") + ("" if not soft else f" | optional: {', '.join(soft)}"))
    if not entries:
        lines.append("RESULT NO-ENTRIES")
    else:
        lines.append(f"RESULT {'ok' if problems == 0 else 'BROKEN'} entries={len(entries)} problems={problems}")
    return lines


def main(argv: list[str] | None = None) -> int:
    lines = report(discover(), "--import" in (argv if argv is not None else sys.argv[1:]))
    print("\n".join(lines))
    return 0 if lines[-1].startswith("RESULT ok") else 1


if __name__ == "__main__":
    sys.exit(main())
