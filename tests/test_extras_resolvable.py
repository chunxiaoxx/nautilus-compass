"""pyproject.toml 里每一组依赖都必须装得上:凡写了版本下限的,PyPI 上至少要有一个版本满足。

2026-12-06 实测:daemon 这一组写了 rank-bm25>=0.2.6,而 PyPI 上只有 0.1、0.2、0.2.1、0.2.2——
`pip install nautilus-compass[daemon]` 自 11/30 起装不上,云端 Docker 构建第一次就倒在这里。
11/30 的干净环境验证只装了基础依赖,没有逐组去装附加依赖。
这个测试要联网问 PyPI(三十来个包,并发取);连不上时跳过并写明原因。
2026-12-07:发版门禁在云机的 Python 3.10 上跑,这个文件导入即败——tomllib 是 3.11 才有的;现在 3.10 上退回 tomli。
"""
import json
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10:tomllib 是 3.11 才进标准库的;pytest 在 3.10 上本来就带着 tomli
    import tomli as tomllib

REPO = Path(__file__).resolve().parent.parent

try:
    from packaging.requirements import Requirement
    from packaging.version import InvalidVersion, Version
except ImportError:  # pragma: no cover
    pytest.skip("packaging is not installed", allow_module_level=True)


def released_versions(name: str) -> tuple[str, list[Version] | None]:
    """(包名, PyPI 上未被撤回的正式版本;None 表示够不着 PyPI)。"""
    url = f"https://pypi.org/pypi/{name.lower().replace('_', '-')}/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=30) as response:
            releases = json.load(response).get("releases") or {}
    except (urllib.error.URLError, OSError, ValueError):
        return name, None
    versions = []
    for text, files in releases.items():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        if version.is_prerelease or not files or all(f.get("yanked") for f in files):
            continue
        versions.append(version)
    return name, versions


def test_every_dependency_group_can_actually_be_installed():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    groups = {"(base)": project["dependencies"], **project["optional-dependencies"]}
    bounded = [(group, Requirement(text)) for group, requirements in groups.items() for text in requirements
               if Requirement(text).specifier]
    with ThreadPoolExecutor(max_workers=8) as pool:
        released = dict(pool.map(released_versions, sorted({requirement.name for _, requirement in bounded})))
    unreachable = sorted(name for name, versions in released.items() if versions is None)
    if unreachable:
        pytest.skip(f"PyPI could not be reached for {', '.join(unreachable)}; cannot judge the version bounds")
    unsatisfiable = [f"{group}: {requirement} — PyPI has {', '.join(str(v) for v in sorted(released[requirement.name])[-5:]) or 'no final release'}"
                     for group, requirement in bounded if not any(version in requirement.specifier for version in released[requirement.name])]
    assert not unsatisfiable, "nobody can install these:\n" + "\n".join(unsatisfiable)
