"""安装态布局回归(2026-11-30)。

现象:发布到 PyPI 的包,pip 安装之后 `compass-mcp` 启动即崩——`ModuleNotFoundError: No module named 'mcp_durable'`。
原因有两层:`mcp_durable`、`metamemory` 两个子包没有打进包;包内代码按仓库根目录的写法互相导入
(`from mcp_durable… import …`、工具函数里的 `from recall import …`),从仓库运行时成立,pip 安装后不成立。
仓库里的测试全部从仓库根目录运行,所以从来没有暴露过。

做法:按 pyproject 的 packages 与 package-dir 把仓库文件摆成安装后的目录结构,放进一个临时目录;
在隔离的子进程里(-I,不继承 PYTHONPATH,工作目录也不是仓库)导入每个命令行入口,逐个触发包内代码里
全部按裸名导入的本地模块(自动从源码里找,新增的也会被覆盖),并跑一遍 MCP 的 initialize 与 tools/list 握手。
修复前这些用例是红的。
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _pyproject():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        pass
    try:
        import tomli
        return tomli.loads(text)
    except ImportError:
        pass
    packages = re.findall(r'"([^"]+)"', re.search(r"^packages\s*=\s*\[(.*?)\]", text, re.M | re.S).group(1))
    mapping = dict(re.findall(r'"([^"]+)"\s*:\s*"([^"]+)"', re.search(r"^package-dir\s*=\s*\{(.*?)\}", text, re.M | re.S).group(1)))
    scripts_block = re.search(r"^\[project\.scripts\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S).group(1)
    scripts = dict(re.findall(r'^([\w-]+)\s*=\s*"([^"]+)"', scripts_block, re.M))
    version = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1)
    return {"tool": {"setuptools": {"packages": packages, "package-dir": mapping}},
            "project": {"scripts": scripts, "version": version}}


def _install_layout(site: Path) -> dict:
    """把仓库里会进 wheel 的文件,按安装后的目录结构拷到 site 下。"""
    data = _pyproject()
    mapping = data["tool"]["setuptools"]["package-dir"]
    for pkg in data["tool"]["setuptools"]["packages"]:
        src = (ROOT / mapping.get(pkg, ".")).resolve()
        dst = site / Path(*pkg.split("."))
        dst.mkdir(parents=True, exist_ok=True)
        pattern = "*.py" if mapping.get(pkg, ".") in (".", "") else "**/*.py"
        for path in src.glob(pattern):
            target = dst / path.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    return data


def _bare_local_names() -> list:
    """包内源码里按裸名(非相对导入)引用的本地顶层模块与包。以仓库根目录为准,这样没打进包的也能被找出来。"""
    mapping = _pyproject()["tool"]["setuptools"]["package-dir"]
    local_top = {p.stem for p in ROOT.glob("*.py")}
    local_top |= {p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").exists()}
    local_top.discard("nautilus_compass")
    sources = list(ROOT.glob("*.py")) + [q for d in mapping.values() if d not in (".", "") for q in (ROOT / d).rglob("*.py")]
    names = set()
    for path in sources:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                targets = [node.module]
            for target in targets:
                top = target.split(".")[0]
                if top in local_top:
                    names.add(top)
    return sorted(names)


def _run_isolated(site: Path, work: Path, code: str, stdin: str = "", *extra_args: str):
    env = {"HOME": str(work), "USERPROFILE": str(work), "PATH": os.environ.get("PATH", ""),
           "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-I", "-c", code, str(site), *extra_args], input=stdin, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", cwd=str(work), env=env, timeout=180)


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def test_every_console_script_module_imports_in_installed_layout(tmp_path):
    site, work = tmp_path / "site", _home(tmp_path)
    data = _install_layout(site)
    modules = sorted({target.split(":")[0] for target in data["project"]["scripts"].values()})
    assert "nautilus_compass.mcp_server" in modules and len(modules) >= 6
    code = ("import importlib, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "for name in sys.argv[2:]:\n"
            "    importlib.import_module(name)\n"
            "print('imported', len(sys.argv) - 2)\n")
    proc = _run_isolated(site, work, code, "", *modules)
    assert proc.returncode == 0, proc.stderr[-1500:]
    # 防"空过":必须真的导入了全部入口模块
    assert proc.stdout.strip().splitlines()[-1] == "imported %d" % len(modules)


def test_every_bare_local_import_resolves_in_installed_layout(tmp_path):
    """包内代码按裸名引用的本地模块,逐个导入。判据:没有一个失败是"找不到我们自己的模块"。
    导入过程中因第三方库没装而失败不算布局问题(是否声明由下一个用例管)。"""
    site, work = tmp_path / "site", _home(tmp_path)
    _install_layout(site)
    names = _bare_local_names()
    local_top = set(names)
    assert {"mcp_durable", "metamemory", "recall", "storage"} <= local_top, names
    code = ("import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import nautilus_compass  # 先导入包,触发安装态的导入兜底\n"
            "failures = []\n"
            "for name in sys.argv[2:]:\n"
            "    try:\n"
            "        __import__(name)\n"
            "    except Exception as error:  # noqa: BLE001\n"
            "        failures.append(name + ': ' + type(error).__name__ + ': ' + str(error)[:120])\n"
            "print(len(sys.argv) - 2)\n"
            "for item in failures:\n"
            "    print(item)\n")
    proc = _run_isolated(site, work, code, "", *names)
    assert proc.returncode == 0, proc.stderr[-1500:]
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == str(len(names))
    ours_missing = [line for line in lines[1:]
                    if any(("No module named '%s'" % top) in line for top in local_top)]
    assert ours_missing == [], "\n".join(lines[1:])


# 导入名 → PyPI 包名(两者不一致的才需要登记)
_PYPI_NAMES = {
    "yaml": "pyyaml", "jwt": "pyjwt", "jose": "python-jose", "google": "google-genai",
    "rank_bm25": "rank-bm25", "inotify_simple": "inotify-simple", "psycopg2": "psycopg2-binary",
    "nacl": "pynacl", "sentence_transformers": "sentence-transformers", "PIL": "pillow",
    "sklearn": "scikit-learn", "cv2": "opencv-python", "dateutil": "python-dateutil",
    "dotenv": "python-dotenv", "serial": "pyserial",
}


def _normalize(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


# 仓库里不存在的本地模块:verify_feishu.py 与 update_held_out_verdict.py 两个开发脚本引用了 feishu_client,
# 但仓库里没有这个文件。它们不在任何命令行入口的调用路径上,留给 3.4.0 的导入整理;登记在此,免得混进"未声明依赖"。
KNOWN_MISSING_LOCAL_MODULES = {"feishu_client"}


def _local_module_names(use_git: bool = True) -> set:
    """仓库里所有本地模块与包的名字。优先用 git 的文件清单(稀疏检出里它也是完整的);
    没有 git 时(例如从压缩包解出来的代码树)回退到文件系统扫描——否则会把自己的模块都当成第三方库。"""
    tracked = None
    if use_git:
        proc = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        if proc.returncode == 0:
            tracked = [Path(name) for name in proc.stdout.splitlines() if name.endswith(".py")]
    if tracked is None:
        tracked = [p for p in ROOT.rglob("*.py") if ".git" not in p.parts and "__pycache__" not in p.parts]
    names = {p.stem for p in tracked}
    names |= {p.parent.name for p in tracked if p.name == "__init__.py"}
    return names


def test_local_module_names_work_with_and_without_git():
    """两种方式都要认得出本地模块;少认一个,依赖声明检查就会把自己的模块报成"未声明的第三方库"。"""
    for use_git in (True, False):
        names = _local_module_names(use_git)
        assert {"mcp_durable", "metamemory", "judges", "recall", "compass_client"} <= names, (use_git, sorted(names)[:20])


def test_third_party_imports_are_declared_somewhere():
    """会进包的代码直接 import 的第三方库,必须在基础依赖或某个可选依赖组里声明过。
    此前 26 个直接引用只声明了 1 个。可选依赖组可以不装,但不能没有声明。"""
    data = _pyproject()
    declared = set()
    for requirement in data["project"].get("dependencies", []):
        declared.add(_normalize(re.split(r"[\s<>=!~;\[]", requirement.strip(), maxsplit=1)[0]))
    for group in data["project"].get("optional-dependencies", {}).values():
        for requirement in group:
            declared.add(_normalize(re.split(r"[\s<>=!~;\[]", requirement.strip(), maxsplit=1)[0]))
    # 本地模块的名字清单:有 git 用文件清单,没有就扫文件系统
    local_anywhere = _local_module_names()
    mapping = data["tool"]["setuptools"]["package-dir"]
    sources = list(ROOT.glob("*.py")) + [q for d in mapping.values() if d not in (".", "") for q in (ROOT / d).rglob("*.py")]
    used = set()
    for path in sources:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                targets = [node.module]
            for target in targets:
                top = target.split(".")[0]
                if top not in sys.stdlib_module_names and top not in local_anywhere and top != "nautilus_compass":
                    used.add(top)
    undeclared = sorted(top for top in used
                         if top not in KNOWN_MISSING_LOCAL_MODULES
                         and _normalize(_PYPI_NAMES.get(top, top)) not in declared)
    assert undeclared == [], undeclared
    assert len(used) >= 20, sorted(used)  # 防"空过":确实扫到了第三方引用


def test_mcp_stdio_handshake_in_installed_layout(tmp_path):
    site, work = tmp_path / "site", _home(tmp_path)
    _install_layout(site)
    code = ("import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from nautilus_compass.mcp_server import main\n"
            "sys.argv = ['compass-mcp']\n"
            "main()\n")
    requests = "".join(json.dumps(item) + "\n" for item in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "layout-test", "version": "0"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}))
    proc = _run_isolated(site, work, code, stdin=requests)
    assert proc.returncode == 0, proc.stderr[-1500:]
    replies = [json.loads(line) for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    by_id = {reply.get("id"): reply for reply in replies}
    assert "serverInfo" in by_id.get(1, {}).get("result", {}), replies
    assert len(by_id.get(2, {}).get("result", {}).get("tools", [])) >= 7, replies


def test_package_dunder_version_matches_pyproject(tmp_path):
    site, work = tmp_path / "site", _home(tmp_path)
    data = _install_layout(site)
    proc = _run_isolated(site, work, "import sys\nsys.path.insert(0, sys.argv[1])\nimport nautilus_compass\nprint(nautilus_compass.__version__)\n")
    assert proc.returncode == 0, proc.stderr[-800:]
    assert proc.stdout.strip().splitlines()[-1] == data["project"]["version"]
