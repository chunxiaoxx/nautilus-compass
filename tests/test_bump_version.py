"""scripts/bump_version.py — write the release version into every place that carries it, or just check them.

The ten sites are the ones tests/test_version_sync.py locks. What must hold: every site moves together; a string
that merely looks like a version but is somebody else's (the registry manifest's tool version, a competitor's
version in a comparison) is left alone; a second run changes nothing; --check tells the truth.
"""
import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bump_version_under_test", REPO / "scripts" / "bump_version.py")
bump = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bump)

FILES = {
    "pyproject.toml": 'version = "3.3.2"\n',
    "package.json": '{\n  "name": "nautilus-compass",\n  "version": "3.3.2"\n}\n',
    ".claude-plugin/plugin.json": '{\n  "version": "3.3.2"\n}\n',
    "npm/package.json": '{\n  "version": "3.3.2"\n}\n',
    "server.json": '{\n  "version": "3.3.2",\n  "packages": [{"version": "3.3.2"}],\n  "_meta": {"tool": "manual-publisher", "version": "1.0.0"}\n}\n',
    "__init__.py": '__version__ = "3.3.2"\n',
    "mcp_server.py": 'SERVER_VERSION = "3.3.2"  # comment\n',
    "compass_http_v09.py": 'SERVER_VERSION = "3.3.2"\n',
    "compass_http.py": 'SERVER_VERSION = "3.3.2"\n',
    "Dockerfile": 'LABEL org.opencontainers.image.version="3.3.2"\n',
}


def fake_root(tmp_path):
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
    (tmp_path / "README.md").write_text("we beat mem0 2.0.19 on LongMemEval-S\n", encoding="utf-8")
    return tmp_path


def test_every_site_moves_together_and_lookalikes_stay(tmp_path):
    root = fake_root(tmp_path)
    assert bump.check(root) == []
    changed = bump.set_version("3.3.3", root)
    assert sorted(changed) == sorted(FILES)
    assert bump.check(root) == []
    assert json.loads((root / "server.json").read_text(encoding="utf-8"))["_meta"]["version"] == "1.0.0"
    assert "mem0 2.0.19" in (root / "README.md").read_text(encoding="utf-8")
    assert bump.set_version("3.3.3", root) == []                    # nothing left to change


def test_check_names_every_site_that_disagrees(tmp_path):
    root = fake_root(tmp_path)
    (root / "Dockerfile").write_text('LABEL org.opencontainers.image.version="0.9.5"\n', encoding="utf-8")
    assert bump.check(root) == ["Dockerfile: 0.9.5"]
