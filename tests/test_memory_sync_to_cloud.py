"""ops/memory_sync_to_cloud.py — one-way copy of this machine's markdown memory files to the cloud store.

What must hold: only *.md under <project>/memory/ are sent; files on the exclusion list never leave the
machine; a missing exclusion list stops the sync instead of sending everything; the cloud side is only
ever added to or updated (tar --keep-newer-files), never deleted from; a failed transfer is reported.
"""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("memory_sync_to_cloud", REPO / "ops" / "memory_sync_to_cloud.py")
ms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ms)


def make_tree(tmp_path):
    root = tmp_path / "projects"
    (root / "proj-a" / "memory" / "sub").mkdir(parents=True)
    (root / "proj-a" / "memory" / "one.md").write_text("one", encoding="utf-8")
    (root / "proj-a" / "memory" / "sub" / "nested.md").write_text("nested", encoding="utf-8")
    (root / "proj-a" / "memory" / "notes.txt").write_text("not markdown", encoding="utf-8")
    (root / "proj-a" / "outside.md").write_text("outside the memory dir", encoding="utf-8")
    (root / "proj-b" / "memory").mkdir(parents=True)
    (root / "proj-b" / "memory" / "two.md").write_text("two", encoding="utf-8")
    (root / "proj-c").mkdir()
    (root / "proj-c" / "no-memory-dir.md").write_text("no memory dir here", encoding="utf-8")
    (root / "a-file.md").write_text("loose file at the root", encoding="utf-8")
    exclusions = tmp_path / "exclusions.txt"
    exclusions.write_text("# credential-like strings found by the scan; one path per line\n\nproj-b/memory/two.md\n", encoding="utf-8")
    return root, exclusions


def test_only_markdown_under_memory_dirs_is_listed(tmp_path):
    root, exclusions = make_tree(tmp_path)
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    assert ms.build_list(root, ms.load_exclusions(empty)) == [
        "proj-a/memory/one.md", "proj-a/memory/sub/nested.md", "proj-b/memory/two.md"]


def test_excluded_files_never_leave_the_machine(tmp_path):
    root, exclusions = make_tree(tmp_path)
    assert ms.build_list(root, ms.load_exclusions(exclusions)) == ["proj-a/memory/one.md", "proj-a/memory/sub/nested.md"]


def test_missing_exclusion_list_stops_the_sync(tmp_path):
    with pytest.raises(ms.SyncError, match="exclusion list"):
        ms.load_exclusions(tmp_path / "does-not-exist.txt")


def test_tar_choice_is_pinned_then_system_then_path(tmp_path, monkeypatch):
    monkeypatch.setattr(ms, "SYSTEM_TAR", tmp_path / "no-such-tar.exe")
    monkeypatch.delenv("COMPASS_SYNC_TAR", raising=False)
    monkeypatch.setattr(ms.shutil, "which", lambda name: "/from/path/tar")
    assert ms.find_tar() == "/from/path/tar"
    (tmp_path / "system-tar.exe").write_bytes(b"")
    monkeypatch.setattr(ms, "SYSTEM_TAR", tmp_path / "system-tar.exe")
    assert ms.find_tar() == str(tmp_path / "system-tar.exe")      # the same tar for the task and for a manual run
    (tmp_path / "pinned-tar.exe").write_bytes(b"")
    monkeypatch.setenv("COMPASS_SYNC_TAR", str(tmp_path / "pinned-tar.exe"))
    assert ms.find_tar() == str(tmp_path / "pinned-tar.exe")


def test_empty_list_sends_nothing(tmp_path, capsys):
    root, _ = make_tree(tmp_path)
    everything = tmp_path / "all.txt"
    everything.write_text("\n".join(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*.md")), encoding="utf-8")
    assert ms.build_list(root, ms.load_exclusions(everything)) == []


class _Pipe:
    def close(self):
        pass


class _Lines:
    """What the receiving side writes to stderr, one line at a time as a real pipe would."""

    def __init__(self, lines):
        self._lines = iter(lines)

    def __iter__(self):
        return self._lines

    def close(self):
        pass


class _FakePopen:
    """Stands in for both processes of the tar | ssh pipeline and records what was asked."""
    calls = []
    codes = (0, 0)
    stderr_lines: list[bytes] = []

    def __init__(self, args, stdout=None, stdin=None, stderr=None):
        self.args = [str(a) for a in args]
        is_sender = "tar" in Path(self.args[0]).name and "-cf" in self.args
        self.stdout = _Pipe() if stdout is not None else None
        self.stderr = _Lines([] if is_sender else _FakePopen.stderr_lines) if stderr is not None else None
        self.stdin = stdin
        self.returncode = None
        _FakePopen.calls.append(self.args)

    def wait(self):
        self.returncode = _FakePopen.codes[0] if "tar" in Path(self.args[0]).name and "-cf" in self.args else _FakePopen.codes[1]
        return self.returncode


def test_push_only_adds_or_updates_and_never_deletes(tmp_path, monkeypatch):
    _FakePopen.calls, _FakePopen.codes, _FakePopen.stderr_lines = [], (0, 0), []
    monkeypatch.setattr(ms, "Popen", _FakePopen)
    result = ms.push(tmp_path, "/home/ubuntu/.claude/projects", "cloud", ["proj-a/memory/one.md"])
    assert result.code == 0 and result.skipped == 0
    tar_args, ssh_args = _FakePopen.calls
    assert "--keep-newer-files" not in tar_args                     # the option belongs to the extracting side
    assert "--keep-newer-files" in ssh_args and "--delete" not in " ".join(ssh_args)
    assert "-T" in tar_args and "--no-recursion" in tar_args    # exactly the listed files, nothing walked
    assert ssh_args[ssh_args.index("-C") + 1] == "/home/ubuntu/.claude/projects"
    assert ssh_args[-3:] == ["-xf", "-", "--keep-newer-files"]


def test_skipped_notices_are_counted_and_real_errors_still_show(tmp_path, monkeypatch, capsys):
    _FakePopen.calls, _FakePopen.codes = [], (0, 0)
    _FakePopen.stderr_lines = [b"tar: Current \xe2\x80\x98a.md\xe2\x80\x99 is newer or same age\n",
                               b"tar: Unexpected EOF in archive\n"]
    monkeypatch.setattr(ms, "Popen", _FakePopen)
    result = ms.push(tmp_path, "/dest", "cloud", ["proj-a/memory/one.md"])
    err = capsys.readouterr().err
    assert result.skipped == 1
    assert "newer or same age" not in err and "Unexpected EOF" in err


def test_failed_transfer_is_reported_not_swallowed(tmp_path, monkeypatch):
    _FakePopen.calls, _FakePopen.codes, _FakePopen.stderr_lines = [], (0, 255), []
    monkeypatch.setattr(ms, "Popen", _FakePopen)
    assert ms.push(tmp_path, "/dest", "cloud", ["proj-a/memory/one.md"]).code == 255
    _FakePopen.codes = (2, 0)
    assert ms.push(tmp_path, "/dest", "cloud", ["proj-a/memory/one.md"]).code == 2


def test_main_lists_without_touching_the_network(tmp_path, capsys, monkeypatch):
    root, exclusions = make_tree(tmp_path)

    def refuse(*args, **kwargs):
        raise AssertionError("the list command must not start a transfer")

    monkeypatch.setattr(ms, "Popen", refuse)
    assert ms.main(["list", "--root", str(root), "--exclusions", str(exclusions)]) == 0
    out = capsys.readouterr().out
    assert "2 files" in out and "proj-b/memory/two.md" not in out and "proj-a/memory/one.md" in out
