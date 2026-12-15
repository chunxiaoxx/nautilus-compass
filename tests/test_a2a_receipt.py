"""Tests for ops/a2a_receipt.py — ed25519 receipts for A2A pilot evidence bundles.

Offline only. Covers the three CLI operations (keygen, sign, verify), the tamper cases a receipt
must reject, the exact bytes that get signed, and a known-answer check against RFC 8032.
"""

import base64
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("a2a_receipt", REPO / "ops" / "a2a_receipt.py")
ar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ar)

# RFC 8032, section 7.1, test vector 1 (empty message): 32-byte seed, public key, signature.
VEC_SECRET = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
VEC_PUBLIC = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
VEC_SIGNATURE = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")


def make_bundle(folder, name="a2a_readonly_2026-12-14.json", run_id="run-20261214-0830", verdict="PASS"):
    doc = {"schema": "a2a_readonly_evidence/1", "run_id": run_id, "program_version": "1.0.0",
           "program_sha256": "ab" * 32, "writes_attempted": False, "calls": [], "checks": [],
           "summary": {"pass": 17, "fail": 0, "unverifiable": 4, "total_calls": 10, "verdict": verdict}}
    path = folder / name
    path.write_bytes((json.dumps(doc, indent=1) + "\n").encode("utf-8"))
    return path


@pytest.fixture
def keys(tmp_path):
    return ar.keygen(tmp_path / "keys", label="pytest")


def signed_and_verified(tmp_path, keys, **kwargs):
    bundle = make_bundle(tmp_path, **kwargs)
    receipt_path = ar.sign(bundle, keys["private"])
    return bundle, receipt_path


def test_keygen_writes_owner_only_private_key_and_public_json(tmp_path):
    keys = ar.keygen(tmp_path / "keys", label="pytest")
    private, public = Path(keys["private"]), Path(keys["public"])
    assert private.parent == public.parent == tmp_path / "keys"
    if os.name != "nt":  # owner-only permission bits exist only on POSIX; the cloud runner is Linux
        assert stat.S_IMODE(private.stat().st_mode) == 0o600
    assert "PRIVATE KEY" in private.read_text(encoding="ascii")
    loaded = serialization.load_pem_private_key(private.read_bytes(), password=None)
    raw = loaded.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    doc = json.loads(public.read_text(encoding="utf-8"))
    assert doc["public_key"] == raw.hex() and len(raw) == 32
    assert doc["key_id"] == keys["key_id"] and doc["label"] == "pytest"
    assert keys["key_id"] == ar.key_id(raw)


def test_keygen_refuses_to_overwrite_an_existing_key(tmp_path):
    first = ar.keygen(tmp_path, label="one")
    with pytest.raises(ar.ReceiptError):
        ar.keygen(tmp_path, label="two")
    assert Path(first["private"]).read_bytes() == Path(first["private"]).read_bytes()
    assert len(list(tmp_path.iterdir())) == 2


def test_sign_then_verify_roundtrip(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt_path.name == "a2a_pilot_receipt_20261214.json" and receipt_path.parent == bundle.parent
    assert receipt["schema"] == ar.SCHEMA and receipt["run_id"] == "run-20261214-0830" and receipt["verdict"] == "PASS"
    assert receipt["bundle"] == bundle.name and receipt["public_key"] == keys["public_key_hex"]
    assert len(base64.b64decode(receipt["signature"], validate=True)) == 64
    assert ar.verify(receipt_path, bundle, trusted=keys["public"]) == (True, "ok")


def test_verify_fails_when_the_bundle_changes_by_one_byte(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    data = bytearray(bundle.read_bytes())
    data[data.index(b'"pass": 17') + 8] = ord("8")
    bundle.write_bytes(bytes(data))
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok and "bundle_sha256" in reason


def test_verify_fails_when_a_statement_field_in_the_receipt_is_edited(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["run_id"] = "run-someone-else"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok and "run_id" in reason


@pytest.mark.parametrize("field", ["signature", "signed_at", "signer", "verdict"])
def test_verify_fails_when_signed_content_is_tampered(tmp_path, keys, field):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if field == "signature":
        raw = bytearray(base64.b64decode(receipt["signature"]))
        raw[0] ^= 1
        receipt["signature"] = base64.b64encode(bytes(raw)).decode("ascii")
    else:
        receipt[field] = receipt[field] + "x"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok


def test_verify_fails_when_the_receipt_names_another_file(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    renamed = bundle.with_name("a2a_readonly_2026-12-15.json")
    bundle.rename(renamed)
    ok, reason = ar.verify(receipt_path, renamed)
    assert not ok and "bundle" in reason


def test_verify_fails_when_signed_by_a_key_other_than_the_trusted_one(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    other = ar.keygen(tmp_path / "other", label="impostor")
    ok, reason = ar.verify(receipt_path, bundle, trusted=other["public"])
    assert not ok and "trusted" in reason


def test_verify_fails_when_the_embedded_key_is_swapped(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    other = ar.keygen(tmp_path / "other", label="impostor")
    receipt["public_key"] = other["public_key_hex"]
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok and "key_id" in reason


def test_verify_ignores_the_receipt_file_layout(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    shuffled = dict(reversed(list(receipt.items())))
    receipt_path.write_text("\n" + json.dumps(shuffled, indent=4) + "\n\n", encoding="utf-8")
    assert ar.verify(receipt_path, bundle, trusted=keys["public"]) == (True, "ok")


@pytest.mark.parametrize("damage", ["missing_field", "extra_field", "unknown_schema", "not_json", "short_signature"])
def test_verify_rejects_malformed_receipts(tmp_path, keys, damage):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    text = receipt_path.read_text(encoding="utf-8")
    receipt = json.loads(text)
    if damage == "missing_field":
        del receipt["verdict"]
        text = json.dumps(receipt)
    elif damage == "extra_field":
        receipt["note"] = "unsigned remark"
        text = json.dumps(receipt)
    elif damage == "unknown_schema":
        receipt["schema"] = "someone-else/1"
        text = json.dumps(receipt)
    elif damage == "not_json":
        text = "{not json"
    else:
        receipt["signature"] = base64.b64encode(b"\x01" * 10).decode("ascii")
        text = json.dumps(receipt)
    receipt_path.write_text(text, encoding="utf-8")
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok and reason


def test_sign_refuses_bundles_that_lack_what_the_receipt_states(tmp_path, keys):
    bundle = make_bundle(tmp_path)
    for field in ("run_id", "program_sha256", "program_version", "summary"):
        doc = json.loads(bundle.read_text(encoding="utf-8"))
        del doc[field]
        bundle.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ar.ReceiptError):
            ar.sign(bundle, keys["private"])
    with pytest.raises(ar.ReceiptError):
        ar.sign(tmp_path / "missing.json", keys["private"])


def test_sign_refuses_a_bundle_whose_name_carries_no_date_unless_an_output_path_is_given(tmp_path, keys):
    bundle = make_bundle(tmp_path, name="evidence.json")
    with pytest.raises(ar.ReceiptError):
        ar.sign(bundle, keys["private"])
    explicit = tmp_path / "receipt.json"
    assert ar.sign(bundle, keys["private"], out=explicit) == explicit
    assert ar.verify(explicit, bundle, trusted=keys["public"]) == (True, "ok")


def test_signed_bytes_are_sorted_compact_ascii_json(tmp_path, keys):
    bundle = make_bundle(tmp_path, run_id="运行-ü")
    receipt_path = ar.sign(bundle, keys["private"], signed_at="2026-12-14T00:30:00Z")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    message = ar.signed_message(receipt)
    expected = json.dumps({k: receipt[k] for k in sorted(ar.STATEMENT_KEYS)}, sort_keys=True,
                          separators=(",", ":"), ensure_ascii=True).encode("ascii")
    assert message == expected
    assert message.startswith(b'{"bundle":"a2a_readonly_2026-12-14.json","bundle_sha256":"')
    assert "\\u8fd0\\u884c" in message.decode("ascii")
    assert ar.STATEMENT_KEYS == tuple(sorted(ar.STATEMENT_KEYS)) and "signature" not in ar.STATEMENT_KEYS


@pytest.mark.parametrize("content, complaint", [
    (b"{not json", "cannot read evidence bundle"),  # not JSON
    (b"[1, 2]", "not a JSON object"),               # JSON, but not an object
    (b'{"run_id": "r"}', "lacks a usable 'program_sha256'"),
    (json.dumps({"run_id": "r", "program_sha256": "ab" * 32, "program_version": "1", "summary": {"verdict": ""}}).encode(),
     "lacks summary.verdict"),
])
def test_sign_refuses_bundles_it_cannot_state_facts_about(tmp_path, keys, content, complaint):
    bundle = tmp_path / "a2a_readonly_2026-12-14.json"
    bundle.write_bytes(content)
    with pytest.raises(ar.ReceiptError, match=complaint):
        ar.sign(bundle, keys["private"])
    assert not (tmp_path / "a2a_pilot_receipt_20261214.json").exists()


def test_a_bundle_that_is_not_there_is_an_io_error_not_a_refusal(tmp_path, keys):
    with pytest.raises(FileNotFoundError):
        ar.sign(tmp_path / "a2a_readonly_2026-12-14.json", keys["private"])
    with pytest.raises(FileNotFoundError):
        ar.verify(tmp_path / "a2a_pilot_receipt_20261214.json", tmp_path / "a2a_readonly_2026-12-14.json")


def test_sign_refuses_to_overwrite_an_existing_receipt(tmp_path, keys):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    with pytest.raises(ar.ReceiptError, match="already exists"):
        ar.sign(bundle, keys["private"])
    assert ar.verify(receipt_path, bundle, trusted=keys["public"]) == (True, "ok")


@pytest.mark.parametrize("damage, complaint", [("json_list", "not a JSON object"), ("bad_hex", "not valid hex or base64"),
                                               ("bad_base64", "not valid hex or base64"), ("long_key", "unexpected key or signature length")])
def test_verify_rejects_receipts_with_unusable_key_or_signature(tmp_path, keys, damage, complaint):
    bundle, receipt_path = signed_and_verified(tmp_path, keys)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if damage == "json_list":
        receipt = [receipt]
    elif damage == "bad_hex":
        receipt["public_key"] = "zz" * 32
    elif damage == "bad_base64":
        receipt["signature"] = "not base64 *"
    else:
        receipt["public_key"] = "ab" * 33
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    ok, reason = ar.verify(receipt_path, bundle)
    assert not ok and complaint in reason


def test_main_runs_the_three_commands_and_maps_failures_to_exit_codes(tmp_path, capsys):
    made = ar.main(["keygen", "--out-dir", str(tmp_path / "keys"), "--label", "in-process"])
    out = capsys.readouterr().out
    assert made == 0 and "key_id " in out and "PRIVATE KEY" not in out
    key, public = str(tmp_path / "keys" / ar.PRIVATE_NAME), str(tmp_path / "keys" / ar.PUBLIC_NAME)
    bundle = make_bundle(tmp_path)
    assert ar.main(["sign", "--bundle", str(bundle), "--key", key]) == 0
    assert "receipt written" in capsys.readouterr().out
    receipt = str(tmp_path / "a2a_pilot_receipt_20261214.json")
    assert ar.main(["verify", "--receipt", receipt, "--bundle", str(bundle), "--key", public]) == 0
    assert "VALID: ok" in capsys.readouterr().out
    bundle.write_bytes(bundle.read_bytes() + b" ")
    assert ar.main(["verify", "--receipt", receipt, "--bundle", str(bundle)]) == 1
    assert "INVALID" in capsys.readouterr().out
    assert ar.main(["sign", "--bundle", str(bundle), "--key", str(tmp_path / "nokey.pem"),
                    "--out", str(tmp_path / "r.json")]) == 2
    assert "nokey.pem" in capsys.readouterr().err
    assert ar.main(["sign", "--bundle", receipt, "--key", key, "--out", str(tmp_path / "r.json")]) == 1
    assert "refused:" in capsys.readouterr().err
    assert ar.main(["keygen", "--out-dir", str(tmp_path / "keys")]) == 1
    assert "refusing to replace" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:
        ar.main(["verify"])
    assert stop.value.code == 2


def test_script_entry_point_runs_as_a_command(tmp_path):
    made = run_cli("keygen", "--out-dir", str(tmp_path / "keys"))
    assert made.returncode == 0 and "key_id " in made.stdout and made.stderr == ""


def test_signature_matches_an_independent_recomputation(tmp_path):
    """Sign with the module, then re-derive the signature from the receipt's own statement bytes."""
    private_pem = tmp_path / "k.pem"
    key = ed25519.Ed25519PrivateKey.from_private_bytes(VEC_SECRET)
    private_pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    public_hex = VEC_PUBLIC.hex()
    bundle = make_bundle(tmp_path)
    receipt_path = ar.sign(bundle, private_pem, signed_at="2026-12-14T00:30:00Z")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["key_id"] == ar.key_id(VEC_PUBLIC) and receipt["public_key"] == public_hex
    message = json.dumps({k: receipt[k] for k in sorted(receipt) if k not in ("signature", "public_key", "verify_command")},
                         sort_keys=True, separators=(",", ":")).encode("ascii")
    expected = key.sign(message)
    assert base64.b64decode(receipt["signature"]) == expected


def test_rfc8032_vector_passes_through_the_module_helpers():
    signature = ar.sign_bytes(VEC_SECRET, b"")
    assert signature == VEC_SIGNATURE
    assert ar.verify_bytes(VEC_PUBLIC, VEC_SIGNATURE, b"")
    assert not ar.verify_bytes(VEC_PUBLIC, VEC_SIGNATURE, b"x")


def run_cli(*args):
    return subprocess.run([sys.executable, str(REPO / "ops" / "a2a_receipt.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


def test_cli_exit_codes(tmp_path):
    out = tmp_path / "keys"
    made = run_cli("keygen", "--out-dir", str(out), "--label", "cli")
    assert made.returncode == 0 and len(list(out.iterdir())) == 2
    bundle = make_bundle(tmp_path)
    receipt = tmp_path / "a2a_pilot_receipt_20261214.json"
    signed = run_cli("sign", "--bundle", str(bundle), "--key", str(out / "a2a_pilot_ed25519_private.pem"))
    assert signed.returncode == 0 and receipt.exists()
    public = str(out / "a2a_pilot_ed25519_public.json")
    assert run_cli("verify", "--receipt", str(receipt), "--bundle", str(bundle), "--key", public).returncode == 0
    bundle.write_bytes(bundle.read_bytes() + b" ")
    assert run_cli("verify", "--receipt", str(receipt), "--bundle", str(bundle)).returncode == 1
    missing = run_cli("verify", "--receipt", str(receipt), "--bundle", str(tmp_path / "nope.json"))
    assert missing.returncode == 2 and "nope.json" in missing.stderr
    nokey = run_cli("sign", "--bundle", str(bundle), "--key", str(tmp_path / "nokey.pem"),
                    "--out", str(tmp_path / "again.json"))
    assert nokey.returncode == 2 and "nokey.pem" in nokey.stderr and not (tmp_path / "again.json").exists()
    assert run_cli("verify").returncode == 2


def test_the_verify_command_in_a_receipt_runs_as_written_from_the_repository_root(tmp_path, keys):
    """2026-12-15: the first signed receipts (Dec 14, 15) named the receipt and the bundle without
    their directory, so the line printed inside the receipt did not run as written. From the
    repository root it must work verbatim."""
    layout = tmp_path / "repo"
    published = layout / ar.PUBLIC_KEY_REPO_PATH
    published.parent.mkdir(parents=True)
    (layout / "ops").mkdir()
    (layout / "ops" / "a2a_receipt.py").write_bytes((REPO / "ops" / "a2a_receipt.py").read_bytes())
    published.write_bytes(Path(keys["public"]).read_bytes())
    bundle = make_bundle(published.parent.parent)
    receipt_path = ar.sign(bundle, keys["private"])
    command = json.loads(receipt_path.read_text(encoding="utf-8"))["verify_command"]

    assert command.startswith("python ops/a2a_receipt.py verify ")
    done = subprocess.run([sys.executable, *command.split()[1:]], cwd=layout,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    assert done.returncode == 0 and "VALID" in done.stdout, done.stdout + done.stderr
