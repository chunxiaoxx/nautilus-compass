"""ops/verbatim_repo.py — the repository's own documents as a verbatim source: where decisions are actually written.

What must hold: every markdown/JSON document under the repository (minus noise directories and oversized files) is
indexed in chunks that keep their coordinates (path and first line), unchanged by any rewriting; a file that did not
change is not read again, a file that changed is read whole again; nothing outside the repository is touched.
Which repository: the checkout being worked in (where the hook or the MCP server stands), else the package's own
checkout; `COMPASS_REPO_ROOT` pins the list, and a second repository's files carry its folder name.
"""
import importlib.util
import os
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vrepo = _load("verbatim_repo_under_test", REPO / "ops" / "verbatim_repo.py")
vr = _load("verbatim_recall_for_repo_test", REPO / "ops" / "verbatim_recall.py")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


DOCS = """# 标题一

第一段讲渠道的决定:Code80 的 opus 上游拒绝并发,只能串行。

## 小节

- 要点 A
- 要点 B

# 标题二

第二段:验真测试的判据登记在这里。
"""
LONG = ("很长的段落。" * 400) + "\n\n最后一句带记号 zzz123。\n"


def test_chunks_keep_coordinates_and_follow_headings(tmp_path):
    write(tmp_path / "docs" / "a.md", DOCS)
    turns = vrepo.file_turns(tmp_path, tmp_path / "docs" / "a.md")
    assert [t["line"] for t in turns] == [1, 5, 10]                      # each heading starts a chunk; the line is where it starts
    assert turns[0]["src"] == "repo:docs/a.md" and turns[0]["role"] == "doc"
    assert "Code80 的 opus 上游拒绝并发" in turns[0]["text"] and "标题二" not in turns[0]["text"]
    assert "验真测试的判据" in turns[2]["text"] and turns[0]["ts"].endswith("Z")


def test_long_sections_are_split_without_losing_the_tail(tmp_path):
    path = write(tmp_path / "docs" / "long.md", LONG)
    turns = vrepo.file_turns(tmp_path, path)
    assert len(turns) > 1 and all(len(t["text"]) <= vrepo.MAX_CHARS for t in turns)
    assert "zzz123" in turns[-1]["text"] and turns[-1]["line"] > 1


def test_index_is_incremental_and_skips_noise(tmp_path, monkeypatch):
    monkeypatch.setattr(vrepo, "CACHE_DIR", tmp_path / "cache")
    root = tmp_path / "repo"
    write(root / "docs" / "a.md", DOCS)
    write(root / "ops" / "notes.json", '{"note": "relay_capacity 的读数 qixuw"}')
    write(root / "runtime" / "audit" / "seat.md", "# 噪声不该进 asdfghjk")
    write(root / "node_modules" / "x" / "y.md", "# 依赖不该进 qwertyuiop")
    write(root / "CLAUDE.md", "# 启动卡\n\ncompass 记忆与验证入口。\n")
    turns, stats = vrepo.build_index(root)
    assert stats["files"] == 3 and stats["read"] == 3 and {t["src"] for t in turns} == {"repo:docs/a.md", "repo:ops/notes.json", "repo:CLAUDE.md"}
    assert all("noise" not in t["src"] and "node_modules" not in t["src"] for t in turns)
    assert vrepo.build_index(root)[1] == {"files": 3, "read": 0, "unchanged": 3}
    time.sleep(0.02)
    write(root / "docs" / "a.md", DOCS + "\n追加一段:参考摘要已入仓。\n")
    turns, stats = vrepo.build_index(root)
    assert stats["read"] == 1 and stats["unchanged"] == 2
    assert any(t["src"] == "repo:docs/a.md" and "参考摘要已入仓" in t["text"] for t in turns)
    hits = vr.search(turns, "relay_capacity qixuw", min_coverage=0.6)
    assert hits and hits[0]["src"] == "repo:ops/notes.json" and hits[0]["line"] == 1


def test_root_is_the_project_being_worked_in_and_oversized_files_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(vrepo, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.delenv("COMPASS_REPO_ROOT", raising=False)
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    write(root / "docs" / "big.md", "x" * (vrepo.MAX_BYTES + 10))
    write(root / "docs" / "AGENTS.md", "# 启动卡\n\n先答清本框身份。\n")
    monkeypatch.setattr(vrepo, "OWN_ROOT", tmp_path / "elsewhere")
    monkeypatch.chdir(root)
    assert vrepo.default_roots() == [root.resolve()]
    turns, stats = vrepo.build_index()
    assert [t["src"] for t in turns] == ["repo:docs/AGENTS.md"] and stats["skipped"] == 1


def test_folder_that_is_not_a_checkout_falls_back_to_the_packages_own_checkout(tmp_path, monkeypatch):
    monkeypatch.delenv("COMPASS_REPO_ROOT", raising=False)
    plain = tmp_path / "notes"                                   # a folder with documents but no .git
    plain.mkdir()
    monkeypatch.chdir(plain)
    own = tmp_path / "own"
    (own / ".git").mkdir(parents=True)
    monkeypatch.setattr(vrepo, "OWN_ROOT", own)
    assert vrepo.default_roots() == [own.resolve()]
    assert vrepo.roots_label() == str(own.resolve())


def test_pinned_roots_are_used_as_listed_and_the_second_repository_is_named_in_coordinates(tmp_path, monkeypatch):
    monkeypatch.setattr(vrepo, "CACHE_DIR", tmp_path / "cache")
    first, second = tmp_path / "alpha", tmp_path / "beta"
    write(first / "docs" / "a.md", "# 甲\n\n甲仓库里定的:kkk111。\n")
    write(second / "docs" / "b.md", "# 乙\n\n乙仓库里定的:kkk222。\n")
    monkeypatch.setenv("COMPASS_REPO_ROOT", os.pathsep.join([str(first), str(second), ""]))
    monkeypatch.chdir(tmp_path)                                  # where we stand must not matter once the list is pinned
    assert vrepo.default_roots() == [first.resolve(), second.resolve()]
    turns = vrepo.all_turns()
    assert {t["src"] for t in turns} == {"repo:docs/a.md", "repo:beta/docs/b.md"}
    assert {t["msg_id"] for t in turns} == {"repo:docs/a.md", "repo:beta/docs/b.md"}     # the id moves with the coordinate
    assert vrepo.roots_label() == f"{first.resolve()} + {second.resolve()}"
    hits = vr.search(turns, "kkk222", min_coverage=1.0)
    assert hits and hits[0]["src"] == "repo:beta/docs/b.md"
    turns, _ = vrepo.build_index(second)                         # one repository on its own keeps the plain coordinate
    assert [t["src"] for t in turns] == ["repo:docs/b.md"]


def test_warm_reads_every_checkout_under_a_folder_once(tmp_path, monkeypatch):
    monkeypatch.setattr(vrepo, "CACHE_DIR", tmp_path / "cache")
    base = tmp_path / "projects"
    for name in ("one", "two"):
        (base / name / ".git").mkdir(parents=True)
        write(base / name / "docs" / f"{name}.md", f"# {name}\n\n{name} 的决定。\n")
    (base / "not_a_checkout").mkdir()
    report = vrepo.warm([base])
    assert [row["root"] for row in report] == [(base / "one").resolve(), (base / "two").resolve()]
    assert all(row["files"] == 1 for row in report)
    again = vrepo.warm([base])
    assert all(row["read"] == 0 and row["unchanged"] == 1 for row in again)
    assert vrepo.warm([tmp_path / "missing"]) == []
