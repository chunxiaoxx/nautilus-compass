"""ops/cloud_tmp_quarantine.py — 云机 /tmp 旧条目挪进隔离区(2026-12-24)。

规矩(用户 2026-12-24 定):云机上的清理只做可撤销的挪动,不删别的框的任何东西。所以要守住的是:正在使用的、
被配置点名的、系统自己的、近期改过的,一个都不能挪;挪走的每一样都进清单,能按清单挪回。
"""
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ops"))

import cloud_tmp_quarantine as ctq  # noqa: E402

DAY = 86400


def make(src, name, age_days, content="x"):
    path = src / name
    if "." in name.rsplit("/", 1)[-1] or name in ("oldfile", "newfile"):
        path.write_text(content, encoding="utf-8")
    else:
        path.mkdir()
        (path / "a.txt").write_text(content, encoding="utf-8")
        os.utime(path / "a.txt", (time.time() - age_days * DAY,) * 2)
    os.utime(path, (time.time() - age_days * DAY,) * 2)
    return path


def setup(tmp_path):
    src, dest = tmp_path / "tmp", tmp_path / "q"
    src.mkdir()
    dest.mkdir()
    return src, dest


def test_only_old_plain_files_and_directories_are_moved(tmp_path):
    src, dest = setup(tmp_path)
    make(src, "oldfile", 20, "x" * 3000)
    make(src, "olddir", 20)
    make(src, "newfile", 0.04)            # an hour old
    make(src, "newdir", 20)               # old file inside, but the directory itself was touched after that
    os.utime(src / "newdir", None)
    rows = {row["name"]: row for row in ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)}
    assert [n for n, r in rows.items() if r["verdict"] == "move"] == ["olddir", "oldfile"]
    assert rows["oldfile"]["kb"] == 3 and rows["olddir"]["kb"] == 1 and rows["oldfile"]["newest"] < time.time() - 19 * DAY
    assert rows["newfile"]["verdict"] == "changed recently" and rows["newdir"]["verdict"] == "changed recently"


def test_system_entries_and_anything_named_by_the_reference_scan_are_left_alone(tmp_path):
    src, dest = setup(tmp_path)
    for name in (".X11-unix", "systemd-private-abc", "snap-private-tmp", "inuse", "named", "amount", "asock"):
        make(src, name, 30)
    refs = {"used": {"inuse", "other"}, "referenced": {"named"}, "mounts": {"amount"}, "sockets": {"asock"}}
    rows = {row["name"]: row for row in ctq.plan(src, dest, time.time() - 14 * DAY, refs, owner=None)}
    assert rows[".X11-unix"]["verdict"] == rows["systemd-private-abc"]["verdict"] == "system directory"
    assert rows["snap-private-tmp"]["verdict"] == "system directory"
    assert rows["inuse"]["verdict"] == "in use by a running process"
    assert rows["named"]["verdict"] == "named in a unit, cron, mount or container config"
    assert rows["amount"]["verdict"] == "holds a mount point"
    assert rows["asock"]["verdict"] == "holds a live socket"


def test_an_entry_that_holds_a_socket_pipe_or_device_is_not_touched(tmp_path, monkeypatch):
    src, dest = setup(tmp_path)
    make(src, "plain", 30)
    make(src, "withsocket", 30)
    real = ctq.scan_tree
    monkeypatch.setattr(ctq, "scan_tree", lambda path: (0.0, 0, True) if path.name == "withsocket" else real(path))
    rows = {row["name"]: row["verdict"] for row in ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)}
    assert rows == {"plain": "move", "withsocket": "holds a socket, pipe or device (or cannot be read)"}


def test_apply_moves_records_and_never_overwrites(tmp_path):
    src, dest = setup(tmp_path)
    make(src, "olddir", 30, "body")
    make(src, "oldfile", 30, "body")
    (dest / "oldfile").write_text("already here", encoding="utf-8")
    rows = ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)
    assert {r["name"]: r["verdict"] for r in rows}["oldfile"] == "already in quarantine"
    moved = ctq.apply(rows, src, dest)
    assert [r["name"] for r in moved] == ["olddir"] and rows[0]["verdict"] == "moved"
    assert not (src / "olddir").exists() and (dest / "olddir" / "a.txt").read_text(encoding="utf-8") == "body"
    assert (dest / "oldfile").read_text(encoding="utf-8") == "already here" and (src / "oldfile").exists()
    logged = (dest / "MOVED.tsv").read_text(encoding="utf-8").splitlines()
    assert logged[0].startswith("# ") and logged[1].startswith("olddir\t") and "moved" in logged[1]
    assert ctq.apply(rows, src, dest) == []                           # a second run has nothing left to do


def test_a_failed_move_is_reported_not_hidden(tmp_path, monkeypatch):
    src, dest = setup(tmp_path)
    make(src, "stuck", 30)
    monkeypatch.setattr(ctq.shutil, "move", lambda *a, **k: (_ for _ in ()).throw(PermissionError("eacces")))
    rows = ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)
    ctq.apply(rows, src, dest)
    assert rows[0]["verdict"] == "FAILED to move: PermissionError" and (src / "stuck").exists()


def test_reference_paths_are_reduced_to_top_level_names():
    got = ctq.top_names(["/tmp/gate/run/x.bin", "/tmp/a/c", "/tmp//dup", "/tmp/dup", "/var/log/x", "/tmp"])
    assert got == {"gate", "a", "dup"}


def test_an_entry_whose_name_has_whitespace_is_never_moved(tmp_path):
    src, dest = setup(tmp_path)                              # the use scan works on space-separated text and cannot see these
    make(src, "a b", 30)
    make(src, "c  d", 30)                                   # a tab cannot even be created on Windows; the rule covers it anyway
    rows = {row["name"]: row["verdict"] for row in ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)}
    assert all(verdict == "name has whitespace in it (the use scan cannot see those)" for verdict in rows.values())


def test_entries_that_look_like_state_a_program_reads_later_stay_where_they_are(tmp_path):
    """12/27 spot check: bounty_state.txt and *_state*.json live in /tmp. Nothing scans for a file a program only reads
    sometimes, so anything named like state is left alone; these are tiny and cost no disk."""
    src, dest = setup(tmp_path)
    for name in ("bounty_state.txt", "job.pid", "x.lock", "gate_state_copy.json", "stateless_dir", "plain.txt"):
        make(src, name, 30)
    rows = {row["name"]: row["verdict"] for row in ctq.plan(src, dest, time.time() - 14 * DAY, {}, owner=None)}
    kept = "looks like state a program may read later (state/pid/lock/sock in the name)"
    assert [rows[n] for n in ("bounty_state.txt", "job.pid", "x.lock", "gate_state_copy.json", "stateless_dir")] == [kept] * 5
    assert rows["plain.txt"] == "move"


def test_plan_checks_the_cheap_reasons_before_walking_a_tree(tmp_path, monkeypatch):
    src, dest = setup(tmp_path)
    make(src, "inuse", 30)
    monkeypatch.setattr(ctq, "scan_tree", lambda path: (_ for _ in ()).throw(AssertionError("must not walk")))
    rows = ctq.plan(src, dest, time.time() - 14 * DAY, {"used": {"inuse"}}, owner=None)
    assert rows[0]["verdict"] == "in use by a running process"
