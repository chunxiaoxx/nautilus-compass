"""Minimal read-only client for the partner's public MCP endpoint (standard library only).

Usage:
  python -I mzz_mcp_probe.py <endpoint> <out_dir> <calls.json>

calls.json is a list of {"name": <tool>, "arguments": {...}}. Only `initialize`,
`tools/list` and `tools/call` are sent. Raw responses are saved under out_dir; a compact
summary is printed. Nothing here writes to the remote service.
"""
import json
import sys
import time
import urllib.error
import urllib.request

PROTOCOL = "2025-06-18"
UA = "compass-readonly-probe/1.0"


def post(endpoint, payload, session_id=None, timeout=90):
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": UA,
        "MCP-Protocol-Version": PROTOCOL,
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    request = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            return response.status, response.headers.get("Content-Type", ""), body, response.headers.get("Mcp-Session-Id")
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), error.read().decode("utf-8", "replace"), None


def parse(content_type, body):
    if "text/event-stream" in content_type:
        messages = []
        for line in body.splitlines():
            if line.startswith("data:"):
                chunk = line[5:].strip()
                if chunk:
                    try:
                        messages.append(json.loads(chunk))
                    except json.JSONDecodeError:
                        messages.append({"_non_json": chunk[:300]})
        return messages
    body = body.strip()
    if not body:
        return []
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return [{"_non_json": body[:500]}]
    return parsed if isinstance(parsed, list) else [parsed]


def last_message(messages):
    return messages[-1] if messages else {}


def show(value, limit):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f" …(+{len(text) - limit} chars)"


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 4:
        print(__doc__)
        return 2
    endpoint, out_dir, calls_path = argv[1], argv[2], argv[3]
    with open(calls_path, "r", encoding="utf-8") as handle:
        calls = json.load(handle)

    status, ctype, body, session_id = post(endpoint, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": PROTOCOL, "capabilities": {},
                   "clientInfo": {"name": "compass-readonly-probe", "version": "1.0"}},
    })
    init = last_message(parse(ctype, body))
    result = init.get("result", {})
    print(f"[initialize] http={status} type={ctype.split(';')[0]} session={'yes' if session_id else 'no'} "
          f"protocol={result.get('protocolVersion')} server={json.dumps(result.get('serverInfo', {}), ensure_ascii=False)}")
    if init.get("error"):
        print("  error:", show(init["error"], 400))

    status, _, _, _ = post(endpoint, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id)
    print(f"[initialized notification] http={status}")

    status, ctype, body, _ = post(endpoint, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session_id)
    listed = last_message(parse(ctype, body)).get("result", {}).get("tools", [])
    print(f"[tools/list] http={status} tools={len(listed)}")
    for tool in listed:
        required = tool.get("inputSchema", {}).get("required", [])
        print(f"  - {tool.get('name')}  required={required}  {show(tool.get('description', ''), 110)}")

    for index, call in enumerate(calls, 1):
        started = time.time()
        status, ctype, body, _ = post(endpoint, {
            "jsonrpc": "2.0", "id": 10 + index, "method": "tools/call",
            "params": {"name": call["name"], "arguments": call.get("arguments", {})},
        }, session_id)
        elapsed = time.time() - started
        messages = parse(ctype, body)
        message = last_message(messages)
        with open(f"{out_dir}/call_{index}_{call['name']}.json", "w", encoding="utf-8") as handle:
            json.dump({"request": call, "http": status, "messages": messages}, handle, ensure_ascii=False, indent=1)
        result = message.get("result", {})
        structured = result.get("structuredContent")
        text = ""
        for block in result.get("content", []) or []:
            if block.get("type") == "text":
                text += block.get("text", "")
        print(f"\n[tools/call #{index}] {call['name']} {json.dumps(call.get('arguments', {}), ensure_ascii=False)}")
        print(f"  http={status} {elapsed:.1f}s is_error={result.get('isError', False)} rpc_error={show(message.get('error'), 300)}")
        print(f"  text: {show(text, 1500)}")
        if structured is not None:
            keys = sorted(structured) if isinstance(structured, dict) else f"list[{len(structured)}]"
            print(f"  structured keys: {keys}")
        time.sleep(1.5)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
