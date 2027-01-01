"""Check the standalone diagnostic without network, Torch, or benchmark downloads."""
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

PACK = Path(__file__).resolve().parents[1] / "bench" / "lmes_review"


def test_arithmetic_is_portable(tmp_path):
    proc = subprocess.run([sys.executable, "-IB", str(PACK / "check.py")],
                          cwd=tmp_path, capture_output=True, text=True, check=True)
    assert "Dataset unchecked" in proc.stdout
    assert "session first 6 any5 11 all5 9 out of 12" in proc.stdout
    assert "routed first 9 any5 12 all5 10 out of 12" in proc.stdout
    assert "window first 10 any5 12 all5 11 out of 12" in proc.stdout


def test_rank_comparison_uses_ids_order_and_full_lists():
    diff = runpy.run_path(str(PACK / "compare.py"))["diff"]
    ref = json.loads((PACK / "rankings.json").read_text(encoding="utf-8"))
    rows = [dict(q, window=q["window"] or q["routed"]) for q in reversed(ref)]
    assert not any(diff(rows, ref).values())
    rows[0]["window"] = list(reversed(rows[0]["window"]))
    assert diff(rows, ref)["window"] == [rows[0]["id"]]
    assert len(diff([dict(q, routed=q["session"]) for q in rows], ref)["routed"]) == 8
    with pytest.raises(SystemExit, match="question set mismatch"):
        diff(rows[1:] + rows[1:2], ref)
    with pytest.raises(SystemExit, match="expected twelve"):
        diff(rows[:-1], ref)


def test_replay_rejects_different_source_before_loading_model(tmp_path):
    sample = runpy.run_path(str(PACK / "replay.py"))["sample"]
    source = tmp_path / "unrelated"
    source.write_bytes(b"[]")
    with pytest.raises(ValueError, match="dataset revision mismatch"):
        list(sample(source))
