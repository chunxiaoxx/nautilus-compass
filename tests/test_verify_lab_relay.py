"""Tests for ops/verify_lab_relay.py — the throwaway relay used for the mozhenzhen verifier test.

A fake upstream stands in for the provider. It records what the relay forwards, so the tests can check the
three promises the test design relies on: the verifier's token never reaches the provider, the provider key
never reaches the verifier, and scenarios differ only in the model mapping.
"""

import http.client
import importlib.util
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("verify_lab_relay", REPO / "ops" / "verify_lab_relay.py")
relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(relay)

UPSTREAM_KEY = "upstream-secret-0001"
SCENARIOS = {"a": {"advertised": "glm-5.3", "upstream": "glm-5.3", "token": "tok-aaaaaaaa", "max_requests": 3},
             "b": {"advertised": "glm-5.3", "upstream": "glm-5.3-flash", "token": "tok-bbbbbbbb", "max_requests": 3},
             "c": {"advertised": "gpt-6.1-sol", "upstream": "glm-5.3-flash", "token": "tok-cccccccc", "max_requests": 3}}


class FakeUpstream(BaseHTTPRequestHandler):
    """Answers like a provider's chat-completions endpoint and remembers every request it got."""
    seen = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        type(self).seen.append({"path": self.path, "authorization": self.headers.get("Authorization"), "body": body})
        if self.path != "/chat/completions":
            return self._json(404, {"error": {"message": "Not Found"}})
        asked = " ".join(str(m.get("content")) for m in body.get("messages", []))
        if "FORCE-500" in asked:
            return self._json(500, {"error": {"code": "500", "message": "upstream exploded"}})
        model, prompt_tokens = body["model"], 11
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunks = [{"id": "c1", "object": "chat.completion.chunk", "model": model, "choices": [{"index": 0, "delta": {"role": "assistant"}}]},
                      {"id": "c1", "object": "chat.completion.chunk", "model": model, "choices": [{"index": 0, "delta": {"content": "好"}}]},
                      {"id": "c1", "object": "chat.completion.chunk", "model": model,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 2, "total_tokens": 13}}]
            for chunk in chunks:
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            return
        message = {"role": "assistant", "content": "好"}
        finish = "stop"
        if body.get("tools"):
            message = {"role": "assistant", "content": None,
                       "tool_calls": [{"id": "call_1", "type": "function",
                                       "function": {"name": body["tools"][0]["function"]["name"], "arguments": '{"city": "北京"}'}}]}
            finish = "tool_calls"
        self._json(200, {"id": "chatcmpl-1", "object": "chat.completion", "created": 1700000000, "model": model,
                         "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                         "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 2, "total_tokens": 13}})

    def _json(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def lab():
    FakeUpstream.seen = []
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    config = {"upstream_base": f"http://127.0.0.1:{upstream.server_port}", "upstream_key": UPSTREAM_KEY,
              "max_output_tokens": 900, "scenarios": SCENARIOS}
    server = relay.make_server(config, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    upstream.shutdown()


def call(base, method, path, token=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, dict(response.headers), response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read().decode("utf-8")


def chat(model="glm-5.3", **extra):
    return {"model": model, "messages": [{"role": "user", "content": "只回复一个字:好"}], **extra}


def test_models_endpoint_lists_only_the_advertised_model_and_needs_the_token(lab):
    assert call(lab, "GET", "/a/v1/models")[0] == 401
    assert call(lab, "GET", "/a/v1/models", "tok-bbbbbbbb")[0] == 401          # another scenario's token
    status, _, text = call(lab, "GET", "/a/v1/models", "tok-aaaaaaaa")
    assert status == 200 and [m["id"] for m in json.loads(text)["data"]] == ["glm-5.3"]
    assert call(lab, "GET", "/c/v1/models", "tok-cccccccc")[2].count("gpt-6.1-sol") == 1
    assert call(lab, "GET", "/a/v1/models/glm-5.3", "tok-aaaaaaaa")[0] == 200
    assert call(lab, "GET", "/a/v1/models/gpt-6.1-sol", "tok-aaaaaaaa")[0] == 404
    assert call(lab, "GET", "/nope/v1/models", "tok-aaaaaaaa")[0] == 404


def test_chat_passes_through_with_the_model_rewritten_and_keys_kept_apart(lab):
    status, headers, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat(max_tokens=64))
    sent = FakeUpstream.seen[-1]
    assert status == 200 and headers["Content-Type"].startswith("application/json")
    payload = json.loads(text)
    assert payload["model"] == "glm-5.3" and payload["choices"][0]["message"]["content"] == "好"
    assert payload["usage"]["total_tokens"] == 13
    assert sent["path"] == "/chat/completions" and sent["authorization"] == "Bearer " + UPSTREAM_KEY
    assert sent["body"]["model"] == "glm-5.3" and sent["body"]["max_tokens"] == 64
    assert sent["body"]["messages"][0]["content"] == "只回复一个字:好"
    assert "tok-aaaaaaaa" not in json.dumps(sent) and UPSTREAM_KEY not in text


def test_scenarios_differ_only_in_the_upstream_model(lab):
    for name, token in (("b", "tok-bbbbbbbb"), ("c", "tok-cccccccc")):
        status, _, text = call(lab, "POST", f"/{name}/v1/chat/completions", token,
                               chat(SCENARIOS[name]["advertised"], temperature=0.3))
        assert status == 200
        assert json.loads(text)["model"] == SCENARIOS[name]["advertised"]
        assert FakeUpstream.seen[-1]["body"]["model"] == "glm-5.3-flash"
        assert FakeUpstream.seen[-1]["body"]["temperature"] == 0.3
        assert json.loads(text)["choices"][0]["message"]["content"] == "好"


def test_streaming_answers_are_forwarded_line_by_line_with_the_model_rewritten(lab):
    status, headers, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat(stream=True))
    assert status == 200 and headers["Content-Type"].startswith("text/event-stream")
    lines = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "[DONE]"
    models = {json.loads(line)["model"] for line in lines[:-1]}
    assert models == {"glm-5.3"}
    assert "好" in text and FakeUpstream.seen[-1]["body"]["stream"] is True


def test_asking_for_a_model_the_scenario_does_not_sell_is_a_404_and_never_reaches_the_provider(lab):
    before = len(FakeUpstream.seen)
    status, _, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat("gpt-6.1-sol"))
    assert status == 404 and json.loads(text)["error"]["code"] == "model_not_found"
    assert len(FakeUpstream.seen) == before


def test_bad_json_and_unknown_routes_are_rejected_without_touching_the_provider(lab):
    before = len(FakeUpstream.seen)
    request = urllib.request.Request(lab + "/a/v1/chat/completions", data=b"{not json",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer tok-aaaaaaaa"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as raised:
        urllib.request.urlopen(request, timeout=20)
    assert raised.value.code == 400
    assert call(lab, "POST", "/a/v1/embeddings", "tok-aaaaaaaa", {"model": "glm-5.3", "input": "x"})[0] == 404
    assert len(FakeUpstream.seen) == before


def test_each_scenario_stops_after_its_request_cap(lab):
    for _ in range(3):
        assert call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat())[0] == 200
    status, _, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat())
    assert status == 429 and json.loads(text)["error"]["type"] == "rate_limit_error"
    assert call(lab, "GET", "/a/v1/models", "tok-aaaaaaaa")[0] == 200        # the cap counts calls, not listing
    assert call(lab, "POST", "/b/v1/chat/completions", "tok-bbbbbbbb", chat())[0] == 200   # other scenarios are untouched
    assert call(lab, "GET", "/a/status", "tok-bbbbbbbb")[0] == 401
    counts = json.loads(call(lab, "GET", "/a/status", "tok-aaaaaaaa")[2])
    assert counts["a"]["chat"] == 3 and counts["b"]["chat"] == 1


def test_output_tokens_are_capped_the_same_way_in_every_scenario(lab):
    call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat(max_tokens=99999))
    assert FakeUpstream.seen[-1]["body"]["max_tokens"] == 900
    call(lab, "POST", "/b/v1/chat/completions", "tok-bbbbbbbb", chat("glm-5.3", max_tokens=32))
    assert FakeUpstream.seen[-1]["body"]["max_tokens"] == 32
    call(lab, "POST", "/c/v1/chat/completions", "tok-cccccccc", chat("gpt-6.1-sol"))
    assert FakeUpstream.seen[-1]["body"]["max_tokens"] == 900


def test_provider_errors_keep_their_status_and_message(lab):
    status, _, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa",
                           chat(messages=[{"role": "user", "content": "FORCE-500"}]))
    assert status == 500 and json.loads(text)["error"]["message"] == "upstream exploded"
    assert UPSTREAM_KEY not in text


def test_responses_api_is_converted_to_chat_completions_and_back(lab):
    body = {"model": "glm-5.3", "instructions": "简短回答", "input": [{"role": "user", "content": [{"type": "input_text", "text": "只回复一个字:好"}]}],
            "max_output_tokens": 40}
    status, _, text = call(lab, "POST", "/a/v1/responses", "tok-aaaaaaaa", body)
    assert status == 200
    sent = FakeUpstream.seen[-1]
    assert sent["path"] == "/chat/completions" and sent["body"]["stream"] is False
    assert sent["body"]["messages"] == [{"role": "system", "content": "简短回答"}, {"role": "user", "content": "只回复一个字:好"}]
    assert sent["body"]["max_tokens"] == 40 and sent["body"]["model"] == "glm-5.3"
    payload = json.loads(text)
    assert payload["object"] == "response" and payload["model"] == "glm-5.3" and payload["status"] == "completed"
    assert payload["output"][0]["content"][0]["text"] == "好"
    assert payload["usage"] == {"input_tokens": 11, "input_tokens_details": {"cached_tokens": 0},
                                "output_tokens": 2, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 13}


def test_responses_api_maps_tool_calls(lab):
    body = {"model": "glm-5.3", "input": "北京天气?", "tools": [{"type": "function", "name": "get_weather", "description": "查天气",
                                                                   "parameters": {"type": "object", "properties": {"city": {"type": "string"}}}}]}
    status, _, text = call(lab, "POST", "/a/v1/responses", "tok-aaaaaaaa", body)
    assert status == 200
    tool = FakeUpstream.seen[-1]["body"]["tools"][0]["function"]
    assert (tool["name"], tool["parameters"]["properties"]) == ("get_weather", {"city": {"type": "string"}})
    call_item = json.loads(text)["output"][0]
    assert call_item["type"] == "function_call" and call_item["name"] == "get_weather"
    assert json.loads(call_item["arguments"]) == {"city": "北京"} and call_item["call_id"] == "call_1"


def test_responses_api_streaming_emits_a_finished_event(lab):
    status, headers, text = call(lab, "POST", "/c/v1/responses", "tok-cccccccc", {"model": "gpt-6.1-sol", "input": "只回复一个字:好", "stream": True})
    assert status == 200 and headers["Content-Type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    types = [event["type"] for event in events]
    assert types[0] == "response.created" and types[-1] == "response.completed"
    assert "response.output_text.delta" in types and [e["sequence_number"] for e in events] == list(range(len(events)))
    assert events[-1]["response"]["model"] == "gpt-6.1-sol"


def log_lines(capsys, count, timeout=5.0):
    """Wait for the relay's worker threads to print their lines: a client can return before the server logs."""
    deadline, lines = time.time() + timeout, []
    while time.time() < deadline:
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
        if len(lines) >= count:
            return lines
        time.sleep(0.02)
    return lines


def test_log_lines_carry_counts_but_no_secrets_or_conversation(lab, capsys):
    call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat())
    call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat("gpt-6.1-sol"))
    call(lab, "POST", "/a/v1/responses", "tok-aaaaaaaa", {"model": "glm-5.3", "input": "私密的问题"})
    lines = log_lines(capsys, 3)
    assert "Traceback" not in capsys.readouterr().err
    for secret in (UPSTREAM_KEY, "tok-aaaaaaaa", "只回复一个字", "私密的问题"):
        assert secret not in json.dumps(lines, ensure_ascii=False)
    assert len(lines) == 3 and {(l["scenario"], l["status"]) for l in lines} == {("a", 200), ("a", 404)}
    assert lines[0]["prompt_tokens"] == 11 and lines[0]["completion_tokens"] == 2 and lines[0]["ms"] >= 0
    assert [line["finish"] for line in lines] == ["stop", "", "stop"]
    assert (lines[2]["prompt_tokens"], lines[2]["completion_tokens"]) == (11, 2)   # usage is counted before the Responses conversion
    call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa", chat(stream=True))
    streamed = log_lines(capsys, 1)[-1]
    assert streamed["finish"] == "stop" and streamed["prompt_tokens"] == 11 and streamed["completion_tokens"] == 2


def test_one_connection_can_carry_several_requests_and_ends_quietly(lab, capsys):
    """Keep-alive, then a hang-up: neither may leave a traceback behind in the relay's own output."""
    url = urllib.parse.urlsplit(lab)
    connection = http.client.HTTPConnection(url.hostname, url.port, timeout=20)
    for model, expected in (("glm-5.3", 200), ("glm-5.3", 200), ("gpt-6.1-sol", 404)):
        connection.request("POST", "/a/v1/chat/completions", json.dumps(chat(model)),
                           {"Content-Type": "application/json", "Authorization": "Bearer tok-aaaaaaaa"})
        response = connection.getresponse()
        payload = json.loads(response.read())
        assert response.status == expected
        assert expected == 404 or payload["model"] == "glm-5.3"
    connection.close()
    time.sleep(0.2)
    err = capsys.readouterr().err
    assert "Traceback" not in err and "Exception occurred" not in err


def test_a_tool_conversation_in_responses_format_becomes_the_matching_chat_messages(lab):
    body = {"model": "glm-5.3", "input": [
        {"role": "user", "content": "北京天气?"},
        {"type": "function_call", "call_id": "call_1", "name": "get_weather", "arguments": '{"city":"北京"}'},
        {"type": "function_call_output", "call_id": "call_1", "output": "晴"}], "max_output_tokens": 99999}
    any_lab = relay.Lab({"upstream_base": "http://127.0.0.1:1", "upstream_key": "k", "max_output_tokens": 900, "scenarios": SCENARIOS})
    chat = relay.responses_to_chat(body, "glm-5.3-flash", any_lab)
    assert chat["model"] == "glm-5.3-flash" and chat["max_tokens"] == 900 and chat["stream"] is False
    assert [m["role"] for m in chat["messages"]] == ["user", "assistant", "tool"]
    assert chat["messages"][1]["tool_calls"][0]["function"] == {"name": "get_weather", "arguments": '{"city":"北京"}'}
    assert chat["messages"][2] == {"role": "tool", "tool_call_id": "call_1", "content": "晴"}
    with pytest.raises(ValueError):
        relay.responses_to_chat({"model": "glm-5.3", "input": []}, "glm-5.3-flash", any_lab)
    assert call(lab, "POST", "/a/v1/responses", "tok-aaaaaaaa", {"model": "glm-5.3", "input": []})[0] == 400


def test_a_provider_failure_before_a_stream_starts_is_returned_as_json(lab):
    status, headers, text = call(lab, "POST", "/a/v1/chat/completions", "tok-aaaaaaaa",
                                 chat(stream=True, messages=[{"role": "user", "content": "FORCE-500"}]))
    assert status == 500 and headers["Content-Type"].startswith("application/json")
    assert json.loads(text)["error"]["message"] == "upstream exploded"


def test_config_is_validated_at_startup():
    with pytest.raises(relay.RelayConfigError):
        relay.Lab({"upstream_base": "http://x", "upstream_key": "k", "scenarios": {}})
    with pytest.raises(relay.RelayConfigError):
        relay.Lab({"upstream_base": "http://x", "upstream_key": "k", "scenarios": {"a": {"advertised": "m", "upstream": "m"}}})
    with pytest.raises(relay.RelayConfigError):
        relay.Lab({"upstream_base": "http://x", "upstream_key": "k",
                   "scenarios": {"a": {"advertised": "m", "upstream": "m", "token": "t", "max_requests": 1},
                                 "b": {"advertised": "m", "upstream": "m", "token": "t", "max_requests": 1}}})
    with pytest.raises(relay.RelayConfigError, match="https"):
        relay.Lab({"upstream_base": "http://example.com/v4", "upstream_key": "k",
                   "scenarios": {"a": {"advertised": "m", "upstream": "m", "token": "t", "max_requests": 1}}})
