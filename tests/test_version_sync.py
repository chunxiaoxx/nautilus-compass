"""Lock the version strings together · Task #60.

pyproject.toml + package.json + .claude-plugin/plugin.json + mcp_server.SERVER_VERSION +
nautilus_compass.__version__ must stay in sync · a mismatch makes the MCP handshake lie to
clients about what they're talking to. This guards the five sites against drift.

2026-11-30:从三处扩到五处。nautilus_compass.__version__ 此前停在 2.3.0 一直没人发现——
它不在任何同步检查里。
2026-12-06:再加三处包外的面——MCP 注册表的 server.json、npm 包装包、Dockerfile 标签。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mcp_server


def _read_pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert m, "pyproject.toml has no top-level version = \"...\""
    return m.group(1)


def _read_package_version() -> str:
    data = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    return data["version"]


def _read_plugin_version() -> str:
    data = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return data["version"]


def _read_dunder_version() -> str:
    # 仓库里没有名为 nautilus_compass 的目录,不能直接 import;按文件执行,并给出 __file__(安装态兜底会用到)
    namespace = {"__file__": str(ROOT / "__init__.py")}
    exec(compile((ROOT / "__init__.py").read_text(encoding="utf-8"), "__init__.py", "exec"), namespace)
    return namespace["__version__"]


def test_all_version_strings_match():
    py = _read_pyproject_version()
    pkg = _read_package_version()
    plugin = _read_plugin_version()
    dunder = _read_dunder_version()
    srv = mcp_server.SERVER_VERSION
    assert py == pkg == plugin == dunder == srv, (
        f"version drift · pyproject={py!r} package={pkg!r} plugin={plugin!r} "
        f"dunder={dunder!r} server={srv!r}"
    )


def test_server_info_reflects_version():
    info = {"name": mcp_server.SERVER_NAME, "version": mcp_server.SERVER_VERSION}
    assert info["version"] == _read_pyproject_version()


def _read_registry_versions() -> tuple[str, str]:
    data = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    return data["version"], data["packages"][0]["version"]


def _read_npm_wrapper_version() -> str:
    return json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))["version"]


def _read_docker_label_version() -> str:
    m = re.search(r'org\.opencontainers\.image\.version="([^"]+)"', (ROOT / "Dockerfile").read_text(encoding="utf-8"))
    assert m, "Dockerfile carries no org.opencontainers.image.version label"
    return m.group(1)


def _read_http_api_versions() -> dict[str, str]:
    """The two HTTP API modules report a version on /healthz. Read as text: importing them needs fastapi."""
    found = {}
    for name in ("compass_http_v09.py", "compass_http.py"):
        m = re.search(r'^SERVER_VERSION = "([^"]+)"', (ROOT / name).read_text(encoding="utf-8"), re.M)
        assert m, f"{name} carries no SERVER_VERSION = \"...\" line"
        found[name] = m.group(1)
    return found


def test_the_surfaces_outside_the_package_carry_the_same_version():
    """2026-12-06:MCP 注册表用的 server.json、npm 包装包、Dockerfile 标签、HTTP 接口自报的版本此前都不在同步检查里——
    各改了一半,发版时没人发现,对外面停在了旧版本(HTTP 接口的 /healthz 一直自报 1.0.1)。"""
    py = _read_pyproject_version()
    assert _read_registry_versions() == (py, py)
    assert _read_npm_wrapper_version() == py
    assert _read_docker_label_version() == py
    assert set(_read_http_api_versions().values()) == {py}, _read_http_api_versions()
