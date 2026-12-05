"""Read-only probe of a compass MCP endpoint: initialize, tools/list, then recall for given projects.
The token is read from a tokens file and never printed. Usage: python3 - <endpoint> <tokens.json> <project>[,<project>...]
"""
import json
import sys
import time
import urllib.error
import urllib.request

endpoint, tokens_path, projects = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
toks = json.load(open(tokens_path, encoding="utf-8"))
cand = sorted(k for k, v in toks.items() if isinstance(v, dict) and "read:*" in (v.get("scopes") or [])
              and not any(str(s).startswith("write") for s in (v.get("scopes") or [])))
print("read-only tokens available:", len(cand))
token = cand[0]


def call(body, sid=None):
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if sid:
        headers["Mcp-Session-Id"] = sid
    req = urllib.request.Request(endpoint, data=json.dumps(body).encode(), headers=headers, method="POST")
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.headers.get("content-type", ""), r.headers.get("mcp-session-id"), r.read().decode("utf-8", "replace"), round(time.time() - t, 2)
    except urllib.error.HTTPError as e:
        return e.code, "", None, e.read().decode("utf-8", "replace")[:160], round(time.time() - t, 2)


def parse(raw):
    raw = raw.strip()
    if raw.startswith("{"):
        return json.loads(raw)
    out = None
    for line in raw.splitlines():
        if line.startswith("data:"):
            try:
                out = json.loads(line[5:].strip())
            except ValueError:
                pass
    return out


st, ct, sid, raw, dt = call({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "entrance-probe", "version": "0"}}})
init = parse(raw) if ct else None
print("initialize:", st, ct.split(";")[0], f"{dt}s", "| server:", (init or {}).get("result", {}).get("serverInfo"))
if st != 200:
    print("body:", raw[:200])
    sys.exit(1)
call({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
st, ct, _, raw, dt = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, sid)
names = [t.get("name") for t in ((parse(raw) or {}).get("result", {}).get("tools") or [])]
print("tools/list:", st, f"{dt}s", "| tool count:", len(names))
for index, project in enumerate(projects):
    for query in ("A2A 试点 参考摘要 维护者公布", "验真测试 模真真 身份不符"):
        st, ct, _, raw, dt = call({"jsonrpc": "2.0", "id": 10 + index, "method": "tools/call",
                                   "params": {"name": "recall", "arguments": {"project": project, "query": query}}}, sid)
        res = (parse(raw) or {}).get("result") or {}
        text = "".join(c.get("text") or "" for c in res.get("content") or [])
        hits, sample = None, ""
        try:
            data = json.loads(text)
            rows = data if isinstance(data, list) else (data.get("results") or data.get("hits") or data.get("items") or [])
            hits = len(rows)
            first = rows[0] if rows else {}
            sample = str(first.get("path") or first.get("file") or first.get("source") or first.get("id") or list(first)[:4])[:110]
        except Exception:
            sample = text[:110].replace("\n", " ")
        print("recall [%s] q=%s: http %s %ss | isError=%s | hits=%s | first=%s" % (project, query[:12], st, dt, res.get("isError"), hits, sample))
