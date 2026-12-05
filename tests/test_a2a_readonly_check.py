"""Tests for ops/a2a_readonly_check.py — offline only, no network access.

Fixture ledgers replay the real fixture-agent chain shapes (cross-account
views, GENESIS anchor, ts-echo entries) observed on 2026-11-22/23 and frozen
in docs/pilots/A2A_X402_198_PILOT_PACKAGE_20261130.md. Digest anchors use the
values published in issue google-agentic-commerce/a2a-x402#198.
"""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "a2a_readonly_check", REPO / "ops" / "a2a_readonly_check.py")
arc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(arc)

D_SEED2 = "4359c71746526ae0259c2682bb1bf7e69556608209a3321ee2e839addf84f232"
D_T1 = "49b710bdb1761dc7b27c1796c382c112ad581c48f74a7e3caaacd3eaeba8c970"
D_T2 = "e40bb972abcab34b603a8712ebf8fc2159073a7cba324b9615bdd09dd45e56af"
PREV_SEED2 = "0beddb4071345c865e7d8f44583bfec42f94fa69ee4ded122d8e81c277915be1"
PUB_T1_PREIMAGE = (
    '{"v":1,"prev_hash":"4359c71746526ae0259c2682bb1bf7e69556608209a3321ee2e839addf84f232",'
    '"from":"fixture-agent-a","to":"fixture-agent-b","amount":"30","unit":"credits",'
    '"reason":"task.complete","ts":"2026-11-22T14:55:13.314Z"}'
)

TS_SEED2, TS_T1, TS_T2 = ("2026-11-22T14:55:13.291Z", "2026-11-22T14:55:13.314Z",
                          "2026-11-22T14:55:13.338Z")


def canon_digest(prev_hash, frm, to, amount, reason, ts):
    preimage = arc.canonical_preimage(prev_hash, frm, to, str(amount), "credits", reason, ts)
    return hashlib.sha256(preimage.encode("utf-8")).hexdigest()


# Self-contained chain rooted at GENESIS so a two-account view closes the loop.
D1T = canon_digest("GENESIS", "SYSTEM", "fixture-agent-a", 100, "fixture-seed", TS_SEED2)
D2T = canon_digest(D1T, "fixture-agent-a", "fixture-agent-b", 30, "task.complete", TS_T1)
D3T = canon_digest(D2T, "fixture-agent-b", "fixture-agent-c", 15, "subtask.reward", TS_T2)


def make_entry(tx_id, direction, counterparty, amount, reason, prev_hash, digest, ts):
    return {"tx_id": tx_id, "direction": direction, "counterparty": counterparty,
            "amount": amount, "unit": "credits", "reason": reason,
            "prev_hash": prev_hash, "digest": digest, "ts": ts,
            "created_at": "2026-11-22T14:55:13.000Z"}


E_SEED2 = make_entry("seed2-uuid", "in", "SYSTEM", 100, "fixture-seed", "GENESIS", D1T, TS_SEED2)
E_T1_A = make_entry("fixture-101", "out", "fixture-agent-b", 30, "task.complete", D1T, D2T, TS_T1)
E_T1_B = make_entry("fixture-101", "in", "fixture-agent-a", 30, "task.complete", D1T, D2T, TS_T1)
E_T2 = make_entry("fixture-102", "out", "fixture-agent-c", 15, "subtask.reward", D2T, D3T, TS_T2)


def ledger_payload(account, entries, balance):
    return {"account_id": account, "balance": balance, "unit": "credits",
            "tx_count": len(entries), "entries": [dict(e) for e in entries]}


def rpc_body(payload):
    return {"jsonrpc": "2.0", "id": 0,
            "result": {"content": [{"type": "text", "text": json.dumps(payload)}],
                       "structuredContent": payload, "isError": False}}


def account_body(account, balance):
    return rpc_body({"account_id": account, "exists": True, "balance": balance,
                     "unit": "credits", "created_at": "2026-11-22T10:53:47.961Z"})


def base_accounts():
    """a-view (out T1, in seed2) + b-view (out T2, in T1) + empty c; chain closed."""
    return {
        "fixture-agent-a": {"account": account_body("fixture-agent-a", 70),
                            "ledger": rpc_body(ledger_payload("fixture-agent-a", [E_T1_A, E_SEED2], 70))},
        "fixture-agent-b": {"account": account_body("fixture-agent-b", 15),
                            "ledger": rpc_body(ledger_payload("fixture-agent-b", [E_T2, E_T1_B], 15))},
        "fixture-agent-c": {"account": account_body("fixture-agent-c", 0),
                            "ledger": rpc_body(ledger_payload("fixture-agent-c", [], 0))},
    }


def run_cli(tmp_path, accounts):
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"accounts": accounts}), encoding="utf-8")
    out = tmp_path / "evidence.json"
    code = arc.main(["--out", str(out), "--offline-fixture", str(fixture)])
    evidence = json.loads(out.read_text(encoding="utf-8"))
    return code, evidence


def rows_of(evidence, check):
    return [r for r in evidence["checks"] if r["check"] == check]


class RecordingTransport:
    def __init__(self):
        self.requests = []

    def post(self, payload):
        self.requests.append(payload)
        return 200, json.dumps(rpc_body({})).encode("utf-8")


class ScriptedTransport:
    """Auto-answers initialize; returns scripted tool payloads in order."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def post(self, payload):
        self.requests.append(payload)
        if payload.get("method") == "initialize":
            body = {"jsonrpc": "2.0", "id": payload["id"],
                    "result": {"protocolVersion": "2025-06-18",
                               "serverInfo": {"name": "fake", "version": "0"}}}
            return 200, json.dumps(body).encode("utf-8")
        body = rpc_body(self.script.pop(0))
        body["id"] = payload["id"]  # echo the request id like a real server
        return 200, json.dumps(body).encode("utf-8")


def test_canonical_preimage_reproduces_published_t1():
    preimage = arc.canonical_preimage(D_SEED2, "fixture-agent-a", "fixture-agent-b", "30",
                                      "credits", "task.complete", TS_T1)
    assert preimage == PUB_T1_PREIMAGE
    assert hashlib.sha256(preimage.encode("utf-8")).hexdigest() == D_T1


# ---- the maintainer's published reference list (added 2026-12-06) ----
# The list only says whether an entry changed; digest recomputation above never uses it.

def write_reference(tmp_path, entries, chain_tail=None):
    path = tmp_path / "reference.json"
    path.write_text(json.dumps({"chain_root": "GENESIS", "chain_tail": chain_tail, "entries": entries}), encoding="utf-8")
    return path


def run_with_reference(tmp_path, reference, accounts=None):
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"accounts": accounts or base_accounts()}), encoding="utf-8")
    out = tmp_path / "evidence.json"
    code = arc.main(["--out", str(out), "--offline-fixture", str(fixture), "--reference", str(reference)])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_reference_rows_pass_when_the_ledger_did_not_change(tmp_path):
    reference = write_reference(tmp_path, [
        {"tx_id": "seed2-uuid", "digest": D1T, "prev_hash": "GENESIS"},
        {"tx_id": "fixture-101", "digest": D2T, "prev_hash": D1T},
        {"tx_id": "fixture-102", "digest": D3T, "prev_hash": D2T}], chain_tail=D3T)
    code, evidence = run_with_reference(tmp_path, reference)
    rows = {r["target"]: r for r in rows_of(evidence, "reference_digest")}
    assert code == 0
    assert {name: row["status"] for name, row in rows.items()} == {
        "seed2-uuid": "pass", "fixture-101": "pass", "fixture-102": "pass"}
    assert rows["fixture-101"]["detail"] == {"published": D2T}
    assert rows_of(evidence, "reference_tail")[0]["status"] == "pass"
    assert not rows_of(evidence, "reference_entries")


def test_reference_rows_fail_when_a_digest_changed(tmp_path):
    reference = write_reference(tmp_path, [
        {"tx_id": "seed2-uuid", "digest": D1T, "prev_hash": "GENESIS"},
        {"tx_id": "fixture-101", "digest": "0" * 64, "prev_hash": D1T},
        {"tx_id": "fixture-102", "digest": D3T, "prev_hash": D2T}])
    code, evidence = run_with_reference(tmp_path, reference)
    rows = {r["target"]: r for r in rows_of(evidence, "reference_digest")}
    assert code == 1 and rows["seed2-uuid"]["status"] == "pass"
    assert rows["fixture-101"]["status"] == "fail" and rows["fixture-101"]["detail"]["observed"] == [D2T]
    assert "published" in rows["fixture-101"]["reason"]


def test_reference_rows_fail_for_missing_and_extra_entries(tmp_path):
    reference = write_reference(tmp_path, [
        {"tx_id": "seed2-uuid", "digest": D1T, "prev_hash": "GENESIS"},
        {"tx_id": "fixture-999", "digest": "1" * 64, "prev_hash": D1T}], chain_tail="2" * 64)
    code, evidence = run_with_reference(tmp_path, reference)
    rows = {r["target"]: r for r in rows_of(evidence, "reference_digest")}
    assert code == 1
    assert rows["fixture-999"]["status"] == "fail" and "not observed" in rows["fixture-999"]["reason"]
    extra = rows_of(evidence, "reference_entries")
    assert extra[0]["status"] == "fail" and extra[0]["detail"]["tx_ids"] == ["fixture-101", "fixture-102"]
    assert rows_of(evidence, "reference_tail")[0]["status"] == "fail"


def test_reference_trouble_is_reported_and_the_chain_checks_still_run(tmp_path):
    code, evidence = run_with_reference(tmp_path, tmp_path / "missing.json")
    row = rows_of(evidence, "reference_digest")[0]
    assert code == 0 and row["status"] == "unverifiable" and "reference file not found" in row["reason"]
    assert any(r["check"] == "digest_recompute" and r["status"] == "pass" for r in evidence["checks"])
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    code, evidence = run_with_reference(tmp_path, bad)
    assert rows_of(evidence, "reference_digest")[0]["status"] == "unverifiable"


def test_without_a_reference_no_reference_rows(tmp_path):
    code, evidence = run_cli(tmp_path, base_accounts())
    assert code == 0 and not [r for r in evidence["checks"] if r["check"].startswith("reference_")]


def test_digest_row_recomputes_real_seed2_anchor():
    entry = make_entry("seed2-uuid", "in", "SYSTEM", 100, "fixture-seed", PREV_SEED2,
                       D_SEED2, TS_SEED2)
    result = arc.digest_row(entry, D_SEED2, ["fixture-agent-a"], "fixture-agent-a")
    assert result["status"] == "pass"
    assert result["detail"]["recomputed"] == D_SEED2


@pytest.mark.parametrize("value,expected", [
    (30, "30"), ("30", "30"), (30.0, "30"), ("12.5", "12.5"),
    (30.5, None), ("abc", None), (True, None), (None, None),
])
def test_amount_canonicalization(value, expected):
    assert arc.amount_to_canonical(value) == expected


def test_chain_intact_all_pass(tmp_path):
    code, evidence = run_cli(tmp_path, base_accounts())
    assert code == 0
    assert evidence["summary"]["verdict"] == "PASS"
    assert evidence["summary"]["fail"] == 0
    assert evidence["summary"]["unverifiable"] == 0
    chain = rows_of(evidence, "chain_link") + rows_of(evidence, "chain_root")
    assert len(rows_of(evidence, "chain_link")) == 3
    assert all(r["status"] == "pass" for r in chain)
    assert all(r["status"] == "pass" for r in rows_of(evidence, "digest_recompute"))
    assert len(rows_of(evidence, "digest_recompute")) == 3
    assert all(r["status"] == "pass" for r in rows_of(evidence, "read_stability"))
    assert all(r["status"] == "pass" for r in rows_of(evidence, "ledger_schema"))


def test_broken_chain_fails_with_exit_1(tmp_path):
    accounts = base_accounts()
    accounts["fixture-agent-a"]["ledger"]["result"]["structuredContent"]["entries"][0]["prev_hash"] = "ab" * 32
    accounts["fixture-agent-b"]["ledger"]["result"]["structuredContent"]["entries"][1]["prev_hash"] = "ab" * 32
    code, evidence = run_cli(tmp_path, accounts)
    assert code == 1
    assert evidence["summary"]["verdict"] == "FAIL"
    broken = [r for r in rows_of(evidence, "chain_link") if r["status"] == "fail"]
    assert any("fixture-101" in r["target"] for r in broken)
    assert all("neither GENESIS nor any digest" in r["reason"] for r in broken)


def test_digest_mismatch_fails_with_exit_1(tmp_path):
    accounts = base_accounts()
    accounts["fixture-agent-b"]["ledger"]["result"]["structuredContent"]["entries"][0]["digest"] = "cd" * 32
    code, evidence = run_cli(tmp_path, accounts)
    assert code == 1
    bad = [r for r in rows_of(evidence, "digest_recompute") if r["status"] == "fail"]
    assert len(bad) == 1
    assert bad[0]["target"].startswith("fixture-102#")
    assert bad[0]["detail"]["recomputed"] == D3T
    assert all(r["status"] == "pass" for r in rows_of(evidence, "chain_link"))


def test_missing_ts_is_unverifiable_not_pass(tmp_path):
    accounts = base_accounts()
    accounts["fixture-agent-a"]["ledger"]["result"]["structuredContent"]["entries"][1]["ts"] = None
    code, evidence = run_cli(tmp_path, accounts)
    assert code == 0  # unverifiable is disclosed, not a failure
    unver = [r for r in rows_of(evidence, "digest_recompute") if r["status"] == "unverifiable"]
    assert len(unver) == 1
    assert "ts is null" in unver[0]["reason"]
    assert evidence["summary"]["unverifiable"] == 1


def test_digest_row_missing_field_is_unverifiable():
    entry = dict(E_T1_A)
    del entry["unit"]
    result = arc.digest_row(entry, D2T, ["fixture-agent-a"], "fixture-agent-a")
    assert result["status"] == "unverifiable"
    assert "unit" in result["reason"]


def test_whitelist_rejects_write_tools_before_any_io():
    transport = RecordingTransport()
    client = arc.GatewayClient(transport, "offline", [])
    with pytest.raises(arc.ToolNotAllowed):
        client.call_tool("settlement.transfer", {"from": "a", "to": "b", "amount": "1"})
    with pytest.raises(arc.ToolNotAllowed):
        client.call_tool("settlement.credit", {"account_id": "fixture-agent-a"})
    with pytest.raises(arc.ToolNotAllowed):
        client.call_tool("settlement.account", {"account_id": "fixture-agent-a"})  # no mode=balance
    with pytest.raises(arc.ToolNotAllowed):
        client.call_tool("settlement.ledger", {"account_id": "a", "limit": 1})
    assert transport.requests == []  # nothing reached the transport
    arc.validate_tool_name("settlement.ledger")  # allowed names pass


def test_evidence_package_shape(tmp_path):
    code, evidence = run_cli(tmp_path, base_accounts())
    assert code == 0
    assert evidence["writes_attempted"] is False
    assert evidence["tool_whitelist"] == ["settlement.account", "settlement.ledger"]
    assert evidence["summary"]["total_calls"] == 10  # initialize + 3 accounts x 3 calls
    assert len(evidence["calls"]) == 10
    for call in evidence["calls"]:
        assert set(call["request_sha256"]) <= set("0123456789abcdef")
        assert (call["request_sha256"] == hashlib.sha256(
            call["request_body"].encode("utf-8")).hexdigest())
        assert (call["response_sha256"] == hashlib.sha256(
            call["response_body"].encode("utf-8")).hexdigest())
    tools = {call["tool"] for call in evidence["calls"] if call["tool"]}
    assert tools == {"settlement.account", "settlement.ledger"}
    assert "settlement.transfer" not in tools
    for call in evidence["calls"]:
        if call["tool"] == "settlement.ledger":
            assert set(call["arguments"]) == {"account_id"}
        if call["tool"] == "settlement.account":
            assert call["arguments"]["mode"] == "balance"
    assert evidence["program_sha256"] == arc.sha256_hex(Path(arc.__file__).read_bytes())
    assert evidence["checks"]


def test_offline_fixture_mode_metadata(tmp_path):
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"accounts": base_accounts()}), encoding="utf-8")
    out = tmp_path / "evidence.json"
    assert arc.main(["--out", str(out), "--offline-fixture", str(fixture)]) == 0
    evidence = json.loads(out.read_text(encoding="utf-8"))
    assert evidence["mode"] == "offline-fixture"
    assert evidence["offline_fixture_sha256"] == arc.sha256_hex(fixture.read_bytes())
    assert evidence["endpoint"] == "offline-fixture"
    assert evidence["server_info"]["serverInfo"]["name"] == "offline-fixture"


def test_missing_fixture_file_exit_2(tmp_path):
    out = tmp_path / "evidence.json"
    code = arc.main(["--out", str(out), "--offline-fixture", str(tmp_path / "nope.json")])
    assert code == 2
    evidence = json.loads(out.read_text(encoding="utf-8"))
    assert evidence["errors"] and evidence["summary"]["verdict"] == "FAIL"


def test_malformed_fixture_exit_2(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    out = tmp_path / "evidence.json"
    assert arc.main(["--out", str(out), "--offline-fixture", str(bad)]) == 2


def test_read_stability_detects_mutating_ledger():
    mutated = dict(E_T1_A, created_at="2026-11-22T14:55:13.999Z")
    transport = ScriptedTransport([
        account_body("fixture-agent-a", 70)["result"]["structuredContent"],
        ledger_payload("fixture-agent-a", [E_T1_A, E_SEED2], 70),
        ledger_payload("fixture-agent-a", [mutated, E_SEED2], 70),
    ])
    client = arc.GatewayClient(transport, "fake://", [])
    rows = []
    payload = arc.verify_account(client, "fixture-agent-a", rows)
    assert payload is not None
    stability = [r for r in rows if r["check"] == "read_stability"][0]
    assert stability["status"] == "fail"
    assert "different bytes" in stability["reason"]
    assert len(transport.requests) == 3


def test_writes_attempted_false_on_schema_failure(tmp_path):
    accounts = base_accounts()
    accounts["fixture-agent-a"]["ledger"] = rpc_body(
        {"account_id": "fixture-agent-a", "balance": 70, "tx_count": 0, "entries": []})
    code, evidence = run_cli(tmp_path, accounts)
    assert code == 1
    assert evidence["writes_attempted"] is False
    assert evidence["summary"]["fail"] >= 1
