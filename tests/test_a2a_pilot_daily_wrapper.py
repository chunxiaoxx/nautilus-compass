"""Tests for ops/a2a_pilot_daily.sh — the cloud cron wrapper — run offline against a stub check program.

The wrapper decides when the pilot runs, when receipts are required, and which exit code cron sees.
These tests pin that control flow: outside the window nothing runs; week 1 writes only the bundle;
from 2026-12-14 every bundle gets a receipt that verifies; signing or verification trouble exits 2;
a failed check keeps its own exit code and is still signed.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "ops" / "a2a_pilot_daily.sh"
_spec = importlib.util.spec_from_file_location("a2a_receipt", REPO / "ops" / "a2a_receipt.py")
ar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ar)

STUB_CHECK = """import json, os, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--out") + 1])
if os.environ.get("STUB_ARGV"):
    Path(os.environ["STUB_ARGV"]).write_text(json.dumps(args), encoding="utf-8")
code = int(os.environ.get("STUB_RC", "0"))
if code != 2:
    out.write_text(json.dumps({"schema": "a2a_readonly_evidence/1", "run_id": "stub", "program_version": "1.0.0",
                               "program_sha256": "cd" * 32,
                               "summary": {"verdict": "PASS" if code == 0 else "FAIL"}}), encoding="utf-8")
sys.exit(code)
"""


@pytest.fixture
def sandbox(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash is not available on this machine")
    ops, out = tmp_path / "ops", tmp_path / "evidence"
    ops.mkdir()
    (ops / "a2a_readonly_check.py").write_text(STUB_CHECK, encoding="utf-8", newline="\n")
    shutil.copy(REPO / "ops" / "a2a_receipt.py", ops / "a2a_receipt.py")
    keys = ar.keygen(tmp_path / "keys", label="wrapper test")
    shutil.copy(keys["public"], ops / "a2a_pilot_ed25519_public.json")
    # bash needs LF; a Windows checkout may hand out CRLF.
    script = tmp_path / "daily.sh"
    script.write_bytes(WRAPPER.read_bytes().replace(b"\r\n", b"\n"))

    def run(today, stub_rc=0, key=None):
        env = dict(os.environ, A2A_TODAY=today, A2A_OPS_DIR=str(ops), A2A_OUT_DIR=str(out),
                   A2A_RECEIPT_KEY=str(key or keys["private"]), A2A_PYTHON=sys.executable, STUB_RC=str(stub_rc),
                   STUB_ARGV=str(tmp_path / "stub.argv"))
        return subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=180)

    return out, keys, run


def test_outside_the_window_nothing_runs(sandbox):
    out, _, run = sandbox
    for day in ("2026-12-06", "2026-12-21"):
        done = run(day)
        assert done.returncode == 0 and "outside pilot window" in done.stdout
    assert not out.exists()


def test_the_check_is_given_the_maintainer_reference_list(sandbox):
    out, _, run = sandbox
    assert run("2026-12-10").returncode == 0
    args = json.loads((out.parent / "stub.argv").read_text(encoding="utf-8"))
    assert "--reference" in args
    assert Path(args[args.index("--reference") + 1]).name == "a2a_pilot_reference_digests.json"


def test_week_one_writes_the_bundle_and_no_receipt(sandbox):
    out, _, run = sandbox
    done = run("2026-12-10")
    assert done.returncode == 0
    assert sorted(p.name for p in out.iterdir() if p.suffix == ".json") == ["a2a_readonly_2026-12-10.json"]


def test_from_december_14_the_bundle_is_signed_and_the_receipt_verifies(sandbox):
    out, keys, run = sandbox
    done = run("2026-12-14")
    assert done.returncode == 0, done.stderr
    bundle, receipt = out / "a2a_readonly_2026-12-14.json", out / "a2a_pilot_receipt_20261214.json"
    assert sorted(p.name for p in out.iterdir()) == [receipt.name, bundle.name]
    assert ar.verify(receipt, bundle, trusted=keys["public"]) == (True, "ok")


def test_a_failed_check_keeps_its_exit_code_and_is_still_signed(sandbox):
    out, keys, run = sandbox
    done = run("2026-12-15", stub_rc=1)
    assert done.returncode == 1
    receipt, bundle = out / "a2a_pilot_receipt_20261215.json", out / "a2a_readonly_2026-12-15.json"
    assert ar.verify(receipt, bundle, trusted=keys["public"]) == (True, "ok")
    assert "FAIL" in (out / "a2a_pilot_receipt_20261215.json").read_text(encoding="utf-8")


def test_a_missing_private_key_fails_loudly(sandbox):
    out, _, run = sandbox
    done = run("2026-12-14", key="no-such-key.pem")
    assert done.returncode == 2 and "receipt signing failed" in done.stderr
    assert sorted(p.name for p in out.iterdir()) == ["a2a_readonly_2026-12-14.json"]


def test_a_check_that_produces_no_bundle_fails_loudly(sandbox):
    out, _, run = sandbox
    done = run("2026-12-16", stub_rc=2)
    assert done.returncode == 2 and "receipt signing failed" in done.stderr
    assert list(out.iterdir()) == []
