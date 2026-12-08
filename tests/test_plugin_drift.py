"""ops/plugin_drift.py — the check behind the registry row "the plugin runs the repository's files".

What must hold: every file the plugin actually runs is compared byte for byte with the repository; identical is
green; a differing, missing or line-ending-only difference is named, and the check fails.
"""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("plugin_drift_under_test", REPO / "ops" / "plugin_drift.py")
drift = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drift)


def twins(tmp_path):
    repo, plugin = tmp_path / "repo", tmp_path / "plugin"
    for name in drift.RUNNING_FILES:
        for base in (repo, plugin):
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# same\n")
    return repo, plugin


def test_identical_copies_pass(tmp_path):
    repo, plugin = twins(tmp_path)
    assert drift.drift(repo, plugin) == []


def test_every_kind_of_drift_is_named(tmp_path):
    repo, plugin = twins(tmp_path)
    (plugin / "hook.sh").write_bytes(b"# changed\n")
    (plugin / "daemon.py").write_bytes(b"# same\r\n")           # line endings only is still a difference
    (plugin / "recall.py").unlink()
    (repo / "feedback.py").unlink()
    problems = drift.drift(repo, plugin)
    assert "hook.sh: 内容不同" in problems and "daemon.py: 内容不同" in problems
    assert "recall.py: 插件目录里没有" in problems and "feedback.py: 仓库里没有" in problems
    assert len(problems) == 4


def test_the_running_list_names_the_hook_and_the_daemon():
    assert {"hook.sh", "daemon.py", "mcp_server.py", "recall.py", "ops/verbatim_recall.py"} <= set(drift.RUNNING_FILES)
