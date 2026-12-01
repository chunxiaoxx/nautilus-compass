"""Tests for ops/verify_lab_submit.py — the client that submits one relay scenario to the verifier.

A fake verifier API stands in for the real one. The tests pin the three requests the client is allowed to
make, the polling stop condition, and the promise that the scenario token never lands in the evidence file.
"""

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("verify_lab_submit", REPO / "ops" / "verify_lab_submit.py")
submit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(submit)

TOKEN = "tok-scenario-a-0001"
RELAY = "https://relay.example/a/v1"


class FakeVerifier(BaseHTTPRequestHandler):
    """Answers the three endpoints the client uses; behaviour is set per test through class attributes."""
    seen = []
    polls_before_done = 0
    reject_models = False

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        type(self).seen.append({"path": self.path, "body": body, "user_agent": self.headers.get("User-Agent")})
        if self.path == "/api/mzz/verification-models":
            if type(self).reject_models:
                return self._json(400, {"error": "无法获取模型列表"})
            return self._json(200, {"items": [{"model_code": "glm-5.3", "model_profile_id": 1889, "verifiable": True},
                                               {"model_code": "other-model", "model_profile_id": 0, "verifiable": False}],
                                      "provider": {"inferred_group": "默认分组"}, "endpoint_host_redacted": "relay.example"})
        if self.path == "/api/mzz/verification-jobs":
            return self._json(200, {"total_estimate": {"token_min": 3000, "token_max": 30000}, "items": [{"id": 77, "status": "queued"}],
                                    "status_token": "st-1"})
        if self.path == "/api/mzz/verification-jobs/status":
            done = len([s for s in type(self).seen if s["path"].endswith("/status")]) > type(self).polls_before_done
            item = {"id": 77, "status": "done" if done else "running"}
            if done:
                item.update(report_id="MZZR20261201120000ABCDEF", conclusion="身份不符", risk_level="high", confidence_level="high")
            return self._json(200, {"items": [item]})
        return self._json(404, {"error": "not found"})

    def _json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def verifier(tmp_path):
    FakeVerifier.seen, FakeVerifier.polls_before_done, FakeVerifier.reject_models = [], 0, False
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeVerifier)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"scenarios": {"a": {"advertised": "glm-5.3", "token": TOKEN}, "c": {"advertised": "gpt-6.1-sol", "token": "tok-c"}}}), encoding="utf-8")
    yield f"http://127.0.0.1:{server.server_port}", tokens
    server.shutdown()


def test_run_makes_exactly_three_kinds_of_request_and_stops_when_the_job_is_done(verifier, tmp_path, capsys):
    FakeVerifier.polls_before_done = 2
    base, tokens = verifier
    out = tmp_path / "evidence.json"
    code = submit.main(["run", "--base", RELAY, "--scenario", "a", "--tokens", str(tokens), "--out", str(out),
                        "--api", base, "--poll-seconds", "0", "--timeout", "5"])
    assert code == 0
    paths = [s["path"] for s in FakeVerifier.seen]
    assert paths == ["/api/mzz/verification-models", "/api/mzz/verification-jobs"] + ["/api/mzz/verification-jobs/status"] * 3
    models, job, first_poll = FakeVerifier.seen[0]["body"], FakeVerifier.seen[1]["body"], FakeVerifier.seen[2]["body"]
    assert models == {"endpoint_url": RELAY, "api_key": TOKEN}
    assert job == {"verification_mode": "quick", "model_profile_id": 1889, "endpoint_url": RELAY, "api_key": TOKEN,
                   "selected_model_codes": ["glm-5.3"], "addon_checks": [], "context_extended": False,
                   "client_compat": False, "group_name": None}
    assert first_poll == {"job_ids": [77], "status_token": "st-1"}
    assert all(s["user_agent"] for s in FakeVerifier.seen)
    evidence = json.loads(out.read_text(encoding="utf-8"))
    assert evidence["scenario"] == "a" and evidence["advertised"] == "glm-5.3" and evidence["endpoint_url"] == RELAY
    assert evidence["verdict"]["conclusion"] == "身份不符" and evidence["verdict"]["report_id"] == "MZZR20261201120000ABCDEF"
    assert evidence["polls"] == 3 and TOKEN not in out.read_text(encoding="utf-8") and TOKEN not in capsys.readouterr().out


def test_compatibility_checks_can_be_switched_on(verifier, tmp_path):
    base, tokens = verifier
    assert submit.main(["run", "--base", RELAY, "--scenario", "a", "--tokens", str(tokens), "--out", str(tmp_path / "e.json"),
                        "--api", base, "--poll-seconds", "0", "--compat"]) == 0
    assert FakeVerifier.seen[1]["body"]["client_compat"] is True


def test_an_unknown_or_unverifiable_model_stops_before_any_job_is_created(verifier, tmp_path):
    base, tokens = verifier
    out = tmp_path / "e.json"
    code = submit.main(["run", "--base", RELAY, "--scenario", "c", "--tokens", str(tokens), "--out", str(out), "--api", base])
    assert code == 1 and [s["path"] for s in FakeVerifier.seen] == ["/api/mzz/verification-models"]
    kept = json.loads(out.read_text(encoding="utf-8"))   # the attempt is recorded, with the reason it stopped
    assert kept["verdict"] is None and "job" not in kept and "verifiable" in kept["stopped"] and TOKEN not in out.read_text(encoding="utf-8")


def test_a_model_list_failure_is_reported_not_retried(verifier, tmp_path, capsys):
    FakeVerifier.reject_models = True
    base, tokens = verifier
    assert submit.main(["run", "--base", RELAY, "--scenario", "a", "--tokens", str(tokens), "--out", str(tmp_path / "e.json"), "--api", base]) == 2
    assert len(FakeVerifier.seen) == 1 and "400" in capsys.readouterr().err and TOKEN not in capsys.readouterr().err


def test_a_job_that_never_finishes_times_out_and_keeps_what_was_seen(verifier, tmp_path):
    FakeVerifier.polls_before_done = 10 ** 6
    base, tokens = verifier
    out = tmp_path / "e.json"
    code = submit.main(["run", "--base", RELAY, "--scenario", "a", "--tokens", str(tokens), "--out", str(out),
                        "--api", base, "--poll-seconds", "0", "--timeout", "0.3"])
    assert code == 3 and json.loads(out.read_text(encoding="utf-8"))["verdict"] is None


def test_token_lookup_never_guesses(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"scenarios": {"a": {"advertised": "m", "token": "x"}}}), encoding="utf-8")
    with pytest.raises(submit.SubmitError):
        submit.scenario_token(path, "zz")
    assert submit.scenario_token(path, "a") == ("m", "x")


def test_an_unreachable_verifier_is_a_submit_error_that_does_not_echo_the_token():
    client = submit.Client("http://127.0.0.1:9", timeout=5)   # nothing listens on the discard port
    with pytest.raises(submit.SubmitError) as raised:
        client.post("/api/mzz/verification-models", {"endpoint_url": RELAY, "api_key": TOKEN})
    assert "failed" in str(raised.value) and TOKEN not in str(raised.value) and client.requests == 1
