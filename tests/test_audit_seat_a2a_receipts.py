"""Tests for the audit seat's receipt check over the pulled A2A pilot evidence (ops/audit_seat_round.py).

The seat runs unattended every morning. From 2026-12-14 every dated evidence bundle must carry an
ed25519 receipt that verifies against the published key; earlier bundles need none.
"""

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "ops" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ar, seat = _load("a2a_receipt"), _load("audit_seat_round")


def make_bundle(folder, day):
    doc = {"schema": "a2a_readonly_evidence/1", "run_id": f"run-{day}", "program_version": "1.0.0",
           "program_sha256": "ab" * 32, "summary": {"pass": 17, "fail": 0, "verdict": "PASS"}}
    path = folder / f"a2a_readonly_{day}.json"
    path.write_bytes((json.dumps(doc, indent=1) + "\n").encode("utf-8"))
    return path


def setup(tmp_path):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    keys = ar.keygen(tmp_path / "keys", label="seat test")
    return evidence, keys


def test_week_one_bundles_need_no_receipt(tmp_path):
    evidence, keys = setup(tmp_path)
    make_bundle(evidence, "2026-12-10")
    make_bundle(evidence, "2026-12-13")
    assert seat.check_a2a_evidence(evidence, keys["public"]) == (2, 0, [])


def test_a_signed_week_two_bundle_counts_as_verified(tmp_path):
    evidence, keys = setup(tmp_path)
    bundle = make_bundle(evidence, "2026-12-14")
    receipt = ar.sign(bundle, keys["private"])
    assert receipt.name == "a2a_pilot_receipt_20261214.json"
    assert seat.check_a2a_evidence(evidence, keys["public"]) == (1, 1, [])


def test_a_week_two_bundle_without_receipt_is_reported(tmp_path):
    evidence, keys = setup(tmp_path)
    make_bundle(evidence, "2026-12-13")
    make_bundle(evidence, "2026-12-14")
    total, verified, problems = seat.check_a2a_evidence(evidence, keys["public"])
    assert (total, verified) == (2, 0)
    assert problems == ["a2a_readonly_2026-12-14.json 缺回执"]


def test_an_altered_bundle_fails_the_check(tmp_path):
    evidence, keys = setup(tmp_path)
    bundle = make_bundle(evidence, "2026-12-15")
    ar.sign(bundle, keys["private"])
    bundle.write_bytes(bundle.read_bytes() + b" ")
    total, verified, problems = seat.check_a2a_evidence(evidence, keys["public"])
    assert (total, verified) == (1, 0)
    assert len(problems) == 1 and problems[0].startswith("a2a_pilot_receipt_20261215.json ") and "bundle_sha256" in problems[0]


def test_a_receipt_from_another_key_fails_the_check(tmp_path):
    evidence, keys = setup(tmp_path)
    bundle = make_bundle(evidence, "2026-12-15")
    ar.sign(bundle, keys["private"])
    impostor = ar.keygen(tmp_path / "impostor", label="impostor")
    _, _, problems = seat.check_a2a_evidence(evidence, impostor["public"])
    assert len(problems) == 1 and "trusted" in problems[0]


def test_a_receipt_without_its_bundle_is_reported(tmp_path):
    evidence, keys = setup(tmp_path)
    bundle = make_bundle(evidence, "2026-12-15")
    receipt = ar.sign(bundle, keys["private"])
    bundle.unlink()
    assert seat.check_a2a_evidence(evidence, keys["public"]) == (0, 0, [f"{receipt.name} 没有对应的证据包"])


def test_files_that_are_not_dated_bundles_are_ignored(tmp_path):
    evidence, keys = setup(tmp_path)
    (evidence / "a2a_readonly_20261130.json").write_text("{}", encoding="utf-8")
    (evidence / "a2a_readonly_2026-11-30_prepilot.json").write_text("{}", encoding="utf-8")
    (evidence / "README.md").write_text("x", encoding="utf-8")
    assert seat.check_a2a_evidence(evidence, keys["public"]) == (0, 0, [])
    assert seat.A2A_RECEIPT_START == "2026-12-14"
    assert seat.A2A_PUBLIC_KEY.name == ar.PUBLIC_NAME and seat.A2A_PUBLIC_KEY.parent.name == "keys"
