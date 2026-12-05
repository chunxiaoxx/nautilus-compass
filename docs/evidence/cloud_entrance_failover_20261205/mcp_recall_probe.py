"""Read-only: does the cloud MCP instance return relevant hits for content that lives in the cloud store?"""
import json
import sys
import time
import urllib.error
import urllib.request

toks = json.load(open("/etc/compass/tokens.json", encoding="utf-8"))
token = sorted(k for k, v in toks.items() if isinstance(v, dict) and "read:*" in (v.get("scopes") or [])
               and not any(str(s).startswith("write") for s in (v.get("scopes") or [])))[0]
URL = sys.argv[1]


def call(body, sid=None):
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if sid:
        headers["Mcp-Session-Id"] = sid
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers, method="POST")
    t = time.time()
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.headers.get("mcp-session-id"), r.read().decode("utf-8", "replace"), round(time.time() - t, 2)


sid, raw, dt = call({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "entrance-probe", "version": "0"}}})
call({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
for project, query in (("C--Users-chunx", "v7 audit submit pip 安装包"), ("leet-capsules", "leet capsules"), (None, "cycle auto 循环卡")):
    args = {"query": query, "top_k": 3}
    if project:
        args["project"] = project
    _, raw, dt = call({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "recall", "arguments": args}}, sid)
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
        for line in raw.splitlines():
            if line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    pass
    res = (data or {}).get("result") or {}
    text = "".join(c.get("text") or "" for c in res.get("content") or [])
    rows = None
    try:
        parsed = json.loads(text)
        rows = parsed if isinstance(parsed, list) else parsed
    except Exception:
        pass
    print("=== project=%s query=%r | %ss | isError=%s | text length %d" % (project, query, dt, res.get("isError"), len(text)))
    if isinstance(rows, list):
        print("   hits:", len(rows))
        for row in rows[:3]:
            print("   -", {k: (str(v)[:70]) for k, v in row.items() if k in ("path", "file", "source", "project", "score", "similarity", "title")} if isinstance(row, dict) else str(row)[:100])
    else:
        print("   raw:", text[:500].replace("\n", " "))
