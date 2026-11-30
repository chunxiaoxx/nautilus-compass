"""测试收集门(ops/test_collection_gate.py)· 2026-11-30。

背景:CI 只跑一份写死的测试清单,清单外的模块导入失败时 CI 照样绿——tests/test_lifecycle_fuse.py
自 10/30 起导入即失败约四周无人知。11/28 直接上 `pytest --collect-only` 又被"导入时 sys.exit"的模块
整个打断,CI 变红。所以收集门要同时满足三件事:逐模块隔离(一个死掉不影响其余)、照 pytest 的规则
决定怎么导入、带基线只拦新增失败。本文件把这三件事钉住。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE_PATH = ROOT / "ops" / "test_collection_gate.py"


def _load_gate():
    spec = importlib.util.spec_from_file_location("test_collection_gate_under_test", GATE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _touch(path: Path, text: str = "x = 1\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_baseline(root: Path, lines) -> None:
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "collection_known_errors.txt").write_text(
        "# baseline\n" + "".join(f"{line}\n" for line in lines), encoding="utf-8")


def _mini_repo(root: Path) -> None:
    """一个模块正常、一个抛异常、一个导入时退出——后两种都会让同进程里的后续模块跟着遭殃。"""
    _touch(root / "tests" / "__init__.py", "")
    _touch(root / "tests" / "test_ok.py", "VALUE = 1\n")
    _touch(root / "tests" / "test_boom.py", "raise RuntimeError('nope')\n")
    _touch(root / "tests" / "test_quit.py", "import sys\nsys.exit(1)\n")
    _touch(root / "tests" / "test_after.py", "VALUE = 2\n")


def test_plan_follows_pytest_prepend_rule(tmp_path):
    """tests/ 有 __init__.py → 从仓根按包导入;没有 __init__.py 的子目录 → 自己当 basedir,按顶层模块名导入。"""
    gate = _load_gate()
    _touch(tmp_path / "tests" / "__init__.py", "")
    _touch(tmp_path / "tests" / "test_a.py")
    _touch(tmp_path / "tests" / "gep" / "test_b.py")
    _touch(tmp_path / "tests" / "test_verifypack" / "__init__.py", "")
    _touch(tmp_path / "tests" / "test_verifypack" / "test_c.py")
    plan = gate.plan_modules(tmp_path)
    by_base = {Path(base).relative_to(tmp_path).as_posix(): [name for name, _ in mods] for base, mods in plan.items()}
    assert by_base == {".": ["tests.test_a", "tests.test_verifypack.test_c"], "tests/gep": ["test_b"]}
    for mods in plan.values():
        for _, rel in mods:
            assert (tmp_path / rel).is_file()


def test_probe_isolates_failures_and_continues(tmp_path):
    """抛异常和 sys.exit 都只算各自一个失败,后面的模块照常检查;原因取自 stderr 最后一行。"""
    gate = _load_gate()
    base = tmp_path / "pkg"
    _touch(base / "a_ok.py", "VALUE = 1\n")
    _touch(base / "b_boom.py", "raise RuntimeError('nope')\n")
    _touch(base / "c_ok.py", "VALUE = 2\n")
    _touch(base / "d_quit.py", "import sys\nsys.exit(3)\n")
    _touch(base / "e_ok.py", "VALUE = 3\n")
    failures, done = gate.probe_group(sys.executable, tmp_path, str(base),
                                      ["a_ok", "b_boom", "c_ok", "d_quit", "e_ok"], timeout=60)
    assert [name for name, _ in failures] == ["b_boom", "d_quit"]
    assert "RuntimeError: nope" in failures[0][1]
    assert "SystemExit" in failures[1][1] or "exit" in failures[1][1].lower()
    assert done == 3


def test_evaluate_splits_new_known_and_stale():
    gate = _load_gate()
    failures = {"a.py": "A", "b.py": "B", "c.py": "C"}
    baseline = [("a.py", None, "登记过,所有平台"), ("b.py", "plan9", "别的平台才会失败"),
                ("d.py", gate.platform(), "本平台登记过,但现在好了")]
    new, known, stale = gate.evaluate(failures, baseline, platform="plan9")
    assert set(new) == {"c.py"}              # c 从未登记 → 新增失败
    assert set(known) == {"a.py", "b.py"}    # a 全平台登记;b 只在 plan9 登记,在这里算数
    assert stale == []                       # d 是别的平台的条目,在 plan9 上不参与比较
    new_here, known_here, stale_here = gate.evaluate(failures, baseline, platform=gate.platform())
    assert set(new_here) == {"b.py", "c.py"}  # b 只在 plan9 登记 → 在这里是新增失败
    assert set(known_here) == {"a.py"}
    assert stale_here == ["d.py"]            # d 登记了却不再失败 → 提示删掉这一行


def test_gate_fails_on_new_failure_and_names_it(tmp_path, capsys):
    gate = _load_gate()
    _mini_repo(tmp_path)
    _write_baseline(tmp_path, [])
    assert gate.main(["--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "tests/test_boom.py" in out and "tests/test_quit.py" in out
    assert "tests/test_ok.py" not in out.split("new failures")[1]


def test_gate_passes_when_failures_are_registered_for_this_platform(tmp_path, capsys):
    gate = _load_gate()
    _mini_repo(tmp_path)
    _write_baseline(tmp_path, [
        "tests/test_boom.py 模块体故意抛异常(测试夹具)",
        f"tests/test_quit.py [{gate.platform()}] 模块体故意退出(测试夹具)",
    ])
    assert gate.main(["--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["new"] == []


def test_gate_ignores_baseline_entries_tagged_for_other_platforms(tmp_path, capsys):
    gate = _load_gate()
    _touch(tmp_path / "tests" / "__init__.py", "")
    _touch(tmp_path / "tests" / "test_win_only.py", "x = 1\n")
    _write_baseline(tmp_path, ["tests/test_win_only.py [win] 只在 Windows 上缺 fcntl"])
    here = gate.platform()
    if here == "win":
        # 本平台就是标记的平台:登记了却不再失败 → 提示删行
        expected_stale = ["tests/test_win_only.py"]
    elif here == "linux":
        # 别的平台才失败 → 在这里必须能导入,也不算失效条目
        expected_stale = []
    else:
        expected_stale = []
    assert gate.main(["--root", str(tmp_path)]) == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["stale"] == expected_stale


def test_baseline_rejects_unknown_platform_tag(tmp_path):
    gate = _load_gate()
    _write_baseline(tmp_path, ["tests/x.py [plan9] 写错了平台标记"])
    try:
        gate.load_baseline(tmp_path / "tests" / "collection_known_errors.txt")
    except ValueError as error:
        assert "plan9" in str(error)
    else:
        raise AssertionError("unknown platform tag must be rejected")


def test_module_level_pytest_skip_is_not_a_failure(tmp_path):
    """pytest.skip(allow_module_level=True) 靠抛异常实现;pytest 收集时记为跳过,收集门也不能当成失败。"""
    gate = _load_gate()
    base = tmp_path / "pkg"
    _touch(base / "s_skip.py", "import pytest\npytest.skip('obsolete', allow_module_level=True)\n")
    _touch(base / "z_ok.py", "VALUE = 1\n")
    failures, done = gate.probe_group(sys.executable, tmp_path, str(base), ["s_skip", "z_ok"], timeout=60)
    assert failures == [] and done == 2


def test_real_repo_plan_covers_the_test_tree():
    """冒烟:对真实仓库排一遍计划,模块数量对得上,且每个模块都指向真实文件。"""
    gate = _load_gate()
    plan = gate.plan_modules(ROOT)
    modules = [rel for mods in plan.values() for _, rel in mods]
    assert len(modules) > 150
    assert all((ROOT / rel).is_file() for rel in modules)
    assert "tests/test_lifecycle_fuse.py" in modules and "tests/gep/test_flywheel_log.py" in modules
