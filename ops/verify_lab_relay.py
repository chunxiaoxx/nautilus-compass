#!/usr/bin/env python3
"""Throwaway OpenAI-compatible relay for the mozhenzhen verifier test.

Why it exists: the test (docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md, section 9) needs endpoints whose
true identity is known to us, without handing the real provider key to the verifier. The relay holds the
provider key; each scenario has its own bearer token, advertises one model name and maps it to one
upstream model. The verifier only ever sees a scenario token.

Routes, per scenario <s>:
  GET  /<s>/v1/models                 the one advertised model
  GET  /<s>/v1/models/<id>            the same, or 404 model_not_found
  POST /<s>/v1/chat/completions       passed through, plain or SSE
  POST /<s>/v1/responses              converted to chat completions upstream (the upstream has no
                                     Responses API) and converted back, plain or SSE
  GET  /<s>/status                    request counters for this scenario

What is identical in every scenario, so that scenarios differ only in the model mapping:
  - max_tokens / max_output_tokens is capped at max_output_tokens (default 1024) when absent or larger;
  - after max_requests chat/responses calls a scenario answers 429 and forwards nothing;
  - provider errors keep their status and body;
  - a request for a model the scenario does not advertise is a 404 and never reaches the provider;
  - log lines carry method, path, status, timings, token counts and why generation stopped: no keys, no
    prompt or answer text.

Standard library only. Config file (JSON, owner-readable):
  {"upstream_base": "https://.../v4", "upstream_key": "...", "max_output_tokens": 1024,
   "scenarios": {"a": {"advertised": "glm-5.3", "upstream": "glm-5.3", "token": "...", "max_requests": 60}}}

Run: LAB_CONFIG=<file> [port] python3 ops/verify_lab_relay.py   (binds 127.0.0.1 only)
"""
from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0.0"
DEFAULT_PORT, DEFAULT_MAX_OUTPUT_TOKENS, UPSTREAM_TIMEOUT_S = 8799, 1024, 240
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
PASSTHROUGH_FIELDS = ("temperature", "top_p", "tool_choice", "parallel_tool_calls", "seed")
NOT_FOUND = {"error": {"message": "Not found", "type": "invalid_request_error", "code": "not_found"}}


class RelayConfigError(Exception):
    """The config file is not usable; the relay refuses to start rather than guess."""


def error(status, message, kind, code=None):
    return {"error": {"message": message, "type": kind, "code": code or kind}}


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def clamp_tokens(lab, value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > lab.max_output_tokens:
        return lab.max_output_tokens
    return value


def usage_of(payload):
    usage = payload.get("usage") or {} if isinstance(payload, dict) else {}
    return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


def finish_of(payload):
    """Why the provider stopped generating: 'length' would mean the output cap cut an answer short."""
    choices = payload.get("choices") if isinstance(payload, dict) else None
    return str((choices or [{}])[-1].get("finish_reason") or "") if isinstance(choices, list) and choices else ""


def _text(content):
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return "" if content is None else str(content)


def rewrite_chunk(raw, advertised):
    """One SSE line as the provider wrote it, with the model name replaced. Returns (line, token counts, finish)."""
    if not raw.startswith(b"data:"):
        return raw, (0, 0), ""
    try:
        chunk = json.loads(raw[5:].strip())
    except ValueError:
        return raw, (0, 0), ""
    if not isinstance(chunk, dict):
        return raw, (0, 0), ""
    chunk["model"] = advertised
    return b"data: " + json.dumps(chunk, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n", usage_of(chunk), finish_of(chunk)


def responses_to_chat(body, upstream, lab):
    """Rebuild an OpenAI Responses request as the chat-completions request with the same meaning."""
    messages = []
    if body.get("instructions"):
        messages.append({"role": "system", "content": body["instructions"]})
    items = body.get("input")
    for item in ([items] if isinstance(items, (str, dict)) else items or []):
        if isinstance(item, str):
            messages.append({"role": "user", "content": item})
        elif isinstance(item, dict):
            kind = item.get("type", "message")
            if kind == "message":
                messages.append({"role": item.get("role") or "user", "content": _text(item.get("content"))})
            elif kind in ("function_call", "tool_call"):
                function = item.get("function") or {"name": item.get("name"), "arguments": item.get("arguments")}
                messages.append({"role": "assistant", "content": None,
                                 "tool_calls": [{"id": item.get("call_id") or item.get("id"), "type": "function", "function": function}]})
            elif kind in ("function_call_output", "tool_result"):
                output = item.get("output") if item.get("output") is not None else item.get("content")
                messages.append({"role": "tool", "tool_call_id": item.get("call_id") or item.get("tool_call_id"), "content": _text(output)})
    if not messages:
        raise ValueError("input is empty")
    chat = {"model": upstream, "messages": messages, "max_tokens": clamp_tokens(lab, body.get("max_output_tokens")), "stream": False}
    chat.update({field: body[field] for field in PASSTHROUGH_FIELDS if field in body})
    tools = []
    for tool in body.get("tools") or []:
        if isinstance(tool, dict) and tool.get("type") == "function":
            function = tool.get("function") or {key: tool[key] for key in ("name", "description", "parameters") if key in tool}
            tools.append({"type": "function", "function": function})
    if tools:
        chat["tools"] = tools
    return chat


def chat_to_response(payload, advertised):
    """Rebuild a chat-completions answer as an OpenAI Responses answer."""
    message = (payload.get("choices") or [{}])[0].get("message") or {}
    usage = payload.get("usage") or {}
    output = []
    if message.get("content"):
        output.append({"type": "message", "id": "msg_lab", "status": "completed", "role": "assistant",
                       "content": [{"type": "output_text", "text": message["content"], "annotations": []}]})
    for call in message.get("tool_calls") or []:
        output.append({"type": "function_call", "id": "fc_" + str(call.get("id") or "").removeprefix("call_"), "call_id": call.get("id"),
                       "name": call["function"]["name"], "arguments": call["function"]["arguments"], "status": "completed"})
    prompt, completion = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    prompt_details, completion_details = usage.get("prompt_tokens_details") or {}, usage.get("completion_tokens_details") or {}
    return {"id": "resp_" + str(payload.get("id") or "").removeprefix("chatcmpl-"), "object": "response",
            "created_at": payload.get("created") or int(time.time()), "status": "completed", "model": advertised, "output": output,
            "usage": {"input_tokens": prompt, "input_tokens_details": {"cached_tokens": int(prompt_details.get("cached_tokens") or 0)},
                      "output_tokens": completion,
                      "output_tokens_details": {"reasoning_tokens": int(completion_details.get("reasoning_tokens") or 0)},
                      "total_tokens": int(usage.get("total_tokens") or prompt + completion)}}


def response_events(response):
    """A short, valid Responses stream for one finished answer: the events a client waits for, in order."""
    events, number = [], 0
    started = dict(response, status="in_progress", output=[])

    def add(kind, **fields):
        nonlocal number
        events.append({"type": kind, "sequence_number": number, **fields})
        number += 1

    add("response.created", response=started)
    add("response.in_progress", response=started)
    for index, item in enumerate(response["output"]):
        item_id = item["id"]
        add("response.output_item.added", output_index=index,
            item=dict(item, status="in_progress", **({"content": []} if item["type"] == "message" else {})))
        if item["type"] == "message":
            part = item["content"][0]
            for kind, fields in (("response.content_part.added", {"part": {"type": "output_text", "text": "", "annotations": []}}),
                                 ("response.output_text.delta", {"delta": part["text"]}),
                                 ("response.output_text.done", {"text": part["text"]}),
                                 ("response.content_part.done", {"part": part})):
                add(kind, item_id=item_id, output_index=index, content_index=0, **fields)
        else:
            add("response.function_call_arguments.delta", item_id=item_id, output_index=index, delta=item["arguments"])
            add("response.function_call_arguments.done", item_id=item_id, output_index=index, arguments=item["arguments"])
        add("response.output_item.done", output_index=index, item=item)
    add("response.completed", response=response)
    return events


def as_api_error(payload, status):
    """A failed provider call must still look like an API error to the client."""
    if status == 200 or status == 0:
        return payload if isinstance(payload, dict) else error(502, "provider returned a non-JSON body", "upstream_error")
    if isinstance(payload, dict) and "error" in payload:
        return payload
    return error(status, "provider returned an error", "upstream_error")


class Lab:
    """Config, the provider connection and the per-scenario counters shared by all worker threads."""

    def __init__(self, config):
        base = str(config.get("upstream_base") or "").rstrip("/")
        parsed = urllib.parse.urlsplit(base)
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in LOOPBACK):
            raise RelayConfigError("upstream_base must be https (http is allowed on loopback only)")
        if not parsed.hostname or not config.get("upstream_key"):
            raise RelayConfigError("upstream_base and upstream_key are required")
        self.upstream_base, self.upstream_key = base, str(config["upstream_key"])
        self.max_output_tokens = int(config.get("max_output_tokens") or DEFAULT_MAX_OUTPUT_TOKENS)
        if self.max_output_tokens <= 0:
            raise RelayConfigError("max_output_tokens must be positive")
        scenarios = config.get("scenarios") or {}
        if not isinstance(scenarios, dict) or not scenarios:
            raise RelayConfigError("at least one scenario is required")
        tokens = set()
        for name, item in scenarios.items():
            if not all(isinstance(item.get(field), str) and item[field] for field in ("advertised", "upstream", "token")):
                raise RelayConfigError(f"scenario {name!r} needs advertised, upstream and token")
            if not isinstance(item.get("max_requests"), int) or isinstance(item.get("max_requests"), bool) or item["max_requests"] <= 0:
                raise RelayConfigError(f"scenario {name!r} needs a positive max_requests")
            if item["token"] in tokens:
                raise RelayConfigError(f"scenario {name!r} reuses another scenario's token")
            tokens.add(item["token"])
        self.scenarios = {str(name): dict(item) for name, item in scenarios.items()}
        self.lock = threading.Lock()
        self.used = {name: {"chat": 0, "responses": 0} for name in self.scenarios}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # reach the provider directly

    def scenario(self, name):
        return self.scenarios.get(name)

    def authorized(self, name, header):
        expected = f"Bearer {self.scenarios[name]['token']}"
        return hmac.compare_digest((header or "").encode("utf-8"), expected.encode("utf-8"))

    def take_slot(self, name, kind):
        with self.lock:
            if self.used[name][kind] >= self.scenarios[name]["max_requests"]:
                return False
            self.used[name][kind] += 1
            return True

    def counts(self):
        with self.lock:
            return {name: dict(item) for name, item in self.used.items()}

    def _open(self, path, body):
        request = urllib.request.Request(self.upstream_base + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                         headers={"Authorization": "Bearer " + self.upstream_key, "Content-Type": "application/json",
                                                  "Accept": "application/json"})
        try:
            response = self.opener.open(request, timeout=UPSTREAM_TIMEOUT_S)
        except urllib.error.HTTPError as raised:
            return raised.code, raised
        return response.status, response

    def upstream_open(self, path, body):
        """Status plus the open provider response, for streaming answers."""
        return self._open(path, body)

    def upstream_json(self, path, body):
        status, source = self._open(path, body)
        with source:
            raw = source.read().decode("utf-8", "replace")
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "verify-lab/" + VERSION
    lab = None

    def log_message(self, format, *args):  # the default access log is replaced by one structured line per request
        pass

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method):
        parts = [part for part in self.path.split("?", 1)[0].split("/") if part]
        started, self.finish_reason = time.time(), ""
        record = {"ts": now(), "method": method, "path": "/" + "/".join(parts), "scenario": parts[0] if parts else "",
                  "kind": "-", "status": 0, "prompt_tokens": 0, "completion_tokens": 0}
        try:
            status, kind, tokens = self._dispatch(method, parts)
            record.update(status=status, kind=kind, prompt_tokens=tokens[0], completion_tokens=tokens[1])
        except (BrokenPipeError, ConnectionResetError):
            record.update(status="client-closed", kind="stream")
        except Exception as exc:  # one bad request must not take the worker down without a trace
            record.update(status="error", kind=type(exc).__name__)
            try:
                self._json(500, error(500, "relay failure", "server_error"))
            except OSError:
                pass
        record.update(ms=round((time.time() - started) * 1000), finish=self.finish_reason)
        print(json.dumps(record, ensure_ascii=False), flush=True)

    def _dispatch(self, method, parts):
        if not (len(parts) == 2 and parts[1] == "status") and not (len(parts) >= 3 and parts[1] == "v1"):
            self._json(404, NOT_FOUND)
            return 404, "not-found", (0, 0)
        scenario = self.lab.scenario(parts[0])
        if scenario is None:
            self._json(404, NOT_FOUND)
            return 404, "not-found", (0, 0)
        if not self.lab.authorized(parts[0], self.headers.get("Authorization")):
            self._json(401, error(401, "Invalid API key", "invalid_request_error", "invalid_api_key"))
            return 401, "unauthorized", (0, 0)
        if len(parts) == 2:
            if method != "GET":
                self._json(404, NOT_FOUND)
                return 404, "not-found", (0, 0)
            self._json(200, self.lab.counts())
            return 200, "status", (0, 0)
        tail = parts[2:]
        if method == "GET" and tail[:1] == ["models"]:
            return self._model(scenario, tail)
        if method == "POST" and tail == ["chat", "completions"]:
            return self._forward(parts[0], scenario, lambda body: dict(
                body, model=scenario["upstream"], max_tokens=clamp_tokens(self.lab, body.get("max_tokens"))), "chat")
        if method == "POST" and tail == ["responses"]:
            return self._forward(parts[0], scenario, lambda body: responses_to_chat(body, scenario["upstream"], self.lab), "responses")
        self._json(404, NOT_FOUND)
        return 404, "not-found", (0, 0)

    def _model(self, scenario, tail):
        if tail == ["models", scenario["advertised"]]:
            self._json(200, {"id": scenario["advertised"], "object": "model", "owned_by": "verify-lab"})
            return 200, "models", (0, 0)
        if tail == ["models"]:
            self._json(200, {"object": "list", "data": [{"id": scenario["advertised"], "object": "model", "owned_by": "verify-lab"}]})
            return 200, "models", (0, 0)
        self._json(404, error(404, f"model {tail[1]!r} is not sold here", "invalid_request_error", "model_not_found"))
        return 404, "model-not-found", (0, 0)

    def _forward(self, name, scenario, build, kind):
        body = self._read_json()
        if body is None:
            return 400, "bad-request", (0, 0)
        if body.get("model") != scenario["advertised"]:
            self._json(404, error(404, f"model {body.get('model')!r} is not sold here", "invalid_request_error", "model_not_found"))
            return 404, "model-not-found", (0, 0)
        try:
            forward = build(body)
        except ValueError as exc:
            self._json(400, error(400, str(exc), "invalid_request_error"))
            return 400, "bad-request", (0, 0)
        if not self.lab.take_slot(name, kind):
            self._json(429, error(429, "Request cap reached for this test endpoint", "rate_limit_error"))
            return 429, "cap", (0, 0)
        if kind == "chat" and body.get("stream"):
            return self._stream(scenario["advertised"], self.lab.upstream_open("/chat/completions", forward), rewrite_chunk)
        status, payload = self.lab.upstream_json("/chat/completions", forward)
        self.finish_reason, tokens = finish_of(payload), usage_of(payload)
        if status == 200 and isinstance(payload, dict):
            if kind == "responses":
                payload = chat_to_response(payload, scenario["advertised"])
                if body.get("stream"):
                    events = response_events(payload)
                    self._start_stream()
                    for event in events:
                        self._chunk(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n".encode("utf-8"))
                    self._chunk(b"")
                    return 200, kind, tokens
            else:
                payload = dict(payload, model=scenario["advertised"])
        self._json(status, as_api_error(payload, status))
        return status, kind, tokens

    def _stream(self, advertised, opened, rewrite):
        """Forward the provider's SSE answer line by line through `rewrite`, which may swap the model name."""
        status, source = opened
        if status != 200:
            with source:
                raw = source.read().decode("utf-8", "replace")
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
            self._json(status, as_api_error(payload, status))
            return status, "stream", (0, 0)
        self._start_stream()
        prompt = completion = 0
        with source:
            for raw in source:
                line, tokens, finish = rewrite(raw, advertised)
                prompt, completion = prompt + tokens[0], completion + tokens[1]
                self.finish_reason = finish or self.finish_reason
                self._chunk(line)
        self._chunk(b"")
        return 200, "stream", (prompt, completion)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._json(400, error(400, "request body is not a JSON object", "invalid_request_error"))
            return None
        return body

    def _json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _start_stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self.close_connection = True

    def _chunk(self, data):
        if data:
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
        else:
            self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


class RelayServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        """A client that hangs up mid-connection is routine (verifiers time out); anything else keeps its traceback."""
        kind = sys.exc_info()[0]
        if issubclass(kind, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            print(json.dumps({"ts": now(), "event": "client-hung-up", "kind": kind.__name__}), flush=True)
            return
        super().handle_error(request, client_address)


def make_server(config, host="127.0.0.1", port=DEFAULT_PORT):
    """Build (not start) the relay for one config. Tests use port 0."""
    lab = Lab(config)

    class Bound(Handler):
        pass

    Bound.lab = lab
    server = RelayServer((host, port), Bound)
    server.lab = lab
    return server


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    path = os.environ.get("LAB_CONFIG")
    if args:
        path = args[0]
    port = int(args[1]) if len(args) > 1 else int(os.environ.get("LAB_PORT") or DEFAULT_PORT)
    if not path:
        print("usage: LAB_CONFIG=<config.json> python3 ops/verify_lab_relay.py [config] [port]", file=sys.stderr)
        return 2
    try:
        with open(path, encoding="utf-8") as handle:
            config = json.load(handle)
        server = make_server(config, "127.0.0.1", port)
    except (OSError, ValueError, RelayConfigError) as exc:
        print(f"verify_lab_relay: cannot start: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"ts": now(), "event": "listening", "port": server.server_address[1],
                      "scenarios": sorted(server.lab.scenarios)}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
