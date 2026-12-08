"""tools/distill_pilot/incremental_distill.py — choosing which sessions to distil must survive a session file
that is a broken symlink or vanishes mid-scan. On the Mac the two-hourly job died on path.stat() for a dangling
symlink, every run, for days (read on 2026-12-08); one bad entry must not stop the batch.
"""
import importlib.util
import json
import os
import sys
import time
import types
from pathlib import Path

import pytest

if sys.platform == "win32":                      # the tool locks its runtime with fcntl (POSIX only); the selection logic does not need it
    sys.modules.setdefault("fcntl", types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=lambda *a, **k: None))

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("incremental_distill_under_test", REPO / "tools" / "distill_pilot" / "incremental_distill.py")
incr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(incr)


def session_file(path: Path, first_user: str = "帮我把这个解析器修一下,附上复现步骤", age_s: int = 3600) -> None:
    """A transcript whose first human turn passes the filters, over MIN_SIZE, older than the writing window."""
    lines = [{"type": "user", "timestamp": "2026-11-01T00:00:00.000Z", "message": {"role": "user", "content": first_user}},
             {"type": "assistant", "timestamp": "2026-11-01T00:00:05.000Z",
              "message": {"role": "assistant", "content": [{"type": "text", "text": "正文" * 6000}]}}]
    path.write_text("\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n", encoding="utf-8")
    stamp = time.time() - age_s
    os.utime(path, (stamp, stamp))


def test_a_dangling_symlink_in_the_bucket_is_skipped(tmp_path):
    bucket = tmp_path / "bucket"
    bucket.mkdir()
    session_file(bucket / "good.jsonl")
    (bucket / "dangling.jsonl").symlink_to(tmp_path / "archived" / "gone.jsonl")     # the target is not there
    state = {"sessions": {}, "memory_dir": str(tmp_path)}
    pending = incr.collect_pending(bucket, tmp_path, state)
    assert [path.name for path, _ in pending] == ["good.jsonl"]
