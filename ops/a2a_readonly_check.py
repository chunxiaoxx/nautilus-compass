#!/usr/bin/env python3
"""A2A-X402 #198 joint read-only pilot: daily settlement-ledger verifier.

Read-only verification of the JiZHiMCP settlement hash chain over MCP streamable HTTP
(JSON-RPC 2.0: initialize, then tools/call). Hard whitelist: only settlement.account
(mode=balance) and settlement.ledger; anything else is refused before any I/O, so no
write path is reachable. Entries are merged across the three fixture-account views and
checked: (a) every prev_hash equals the parent entry's digest with exactly one literal
"GENESIS" root (chain_link/chain_root/chain_fork); (b) fully observable entries are
rebuilt per the canonical spec -- SHA-256 of compact JSON {v, prev_hash, from, to,
amount, unit, reason, ts} with fixed key order, amount as decimal string, from/to derived
from the account view (digest_recompute) -- and compared to the stored digest; ts=null
pre-fix entries and missing fields are "unverifiable", never pass; (c) the same account
read twice (byte-identical request, same JSON-RPC id) must return identical bytes.
Exit codes: 0 all checks passed (unverifiable disclosed); 1 some check failed;
2 program/network error. Offline fixture: {"accounts": {"<acct>": {"account": <rpc body>,
"ledger": <rpc body>}}} replaces the network; each body is a JSON-RPC response object
(dict) or raw JSON string.
"""
import argparse, hashlib, json, re, sys, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

VERSION, SCHEMA = "1.0.0", "a2a_readonly_evidence/1"
DEFAULT_ENDPOINT = "https://mcp.xn--5kvtwv52d.com/mcp/gateway"
DEFAULT_ACCOUNTS = ("fixture-agent-a", "fixture-agent-b", "fixture-agent-c")
ALLOWED_TOOLS = frozenset({"settlement.account", "settlement.ledger"})
GENESIS, PASS, FAIL, UNVER = "GENESIS", "pass", "fail", "unverifiable"
MCP_PROTOCOL_VERSION, CLIENT_INFO = "2025-06-18", {"name": "nautilus-compass-readonly-check", "version": VERSION}
CANON_KEYS = ("v", "prev_hash", "from", "to", "amount", "unit", "reason", "ts")
CHAIN_FIELDS = ("tx_id", "digest", "prev_hash", "amount", "unit", "reason", "ts", "created_at")
HEX64, DECIMAL_RE = re.compile(r"^[0-9a-f]{64}$"), re.compile(r"^-?\d+(\.\d+)?$")


class RunnerError(Exception):
    """Program/network/protocol error -> exit code 2."""

class ToolNotAllowed(RunnerError):
    """Any tool or argument outside the frozen read-only surface, refused before I/O."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(check, target, status, reason=None, detail=None):
    item = {"check": check, "target": target, "status": status}
    item.update({k: v for k, v in (("reason", reason), ("detail", detail)) if v})
    return item


def serialize_jsonrpc(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def validate_tool_name(tool) -> None:
    if tool not in ALLOWED_TOOLS:
        raise ToolNotAllowed(f"tool {tool!r} is not on the read-only whitelist {sorted(ALLOWED_TOOLS)}")


def validate_endpoint(url) -> None:
    parsed = urllib.parse.urlsplit(url)
    ok = parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))
    if not ok: raise RunnerError(f"endpoint must be https (or http on localhost): {url!r}")


def canonical_preimage(prev_hash, frm, to, amount, unit, reason, ts) -> str:
    fields = {"v": 1, "prev_hash": prev_hash, "from": frm, "to": to, "amount": amount,
              "unit": unit, "reason": reason, "ts": ts}
    return json.dumps({k: fields[k] for k in CANON_KEYS}, ensure_ascii=False, separators=(",", ":"))


def amount_to_canonical(value):
    if isinstance(value, bool): return None
    if isinstance(value, (int, float)): return str(int(value)) if float(value).is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        return text if DECIMAL_RE.fullmatch(text) else None
    return None


def parse_response_body(body: bytes) -> dict:
    """Parse the JSON-RPC response (plain JSON; anything else stops loudly)."""
    try:
        obj = json.loads(body.decode("utf-8", errors="replace").strip())
    except json.JSONDecodeError as exc:
        raise RunnerError("gateway response is not JSON") from exc
    if not isinstance(obj, dict): raise RunnerError("gateway response is not a JSON-RPC object")
    return obj


def extract_tool_payload(result):
    structured = result.get("structuredContent")
    if isinstance(structured, dict): return structured, None
    content = result.get("content")
    text = content[0].get("text") if isinstance(content, list) and content else None
    if isinstance(text, str):
        try: parsed = json.loads(text)
        except json.JSONDecodeError: return None, "content[0].text is not valid JSON"
        if isinstance(parsed, dict): return parsed, None
        return None, "content[0].text is not a JSON object"
    return None, "no structuredContent/parsable content[0].text"


class HttpTransport:
    def __init__(self, endpoint, timeout_s=30):
        self.endpoint, self.timeout_s, self.session_id = endpoint, timeout_s, None

    def post(self, payload):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session_id: headers["Mcp-Session-Id"] = self.session_id
        request = urllib.request.Request(self.endpoint, data=serialize_jsonrpc(payload),
                                         headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                status, body, session = resp.status, resp.read(), resp.headers.get("Mcp-Session-Id")
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403): raise RunnerError(f"gateway requires auth (HTTP {exc.code}); not guessing credentials") from exc
            raise RunnerError(f"gateway returned HTTP {exc.code}") from exc
        except OSError as exc:  # URLError, timeouts, refused connections
            raise RunnerError(f"network error reaching gateway: {exc}") from exc
        if session: self.session_id = session
        return status, body


class OfflineTransport:
    def __init__(self, fixture):
        self.fixture = fixture

    def _body_bytes(self, body, request_id):
        if isinstance(body, str):
            try: body = json.loads(body)
            except json.JSONDecodeError as exc:
                raise RunnerError(f"offline fixture body is not valid JSON: {exc}") from exc
        if not isinstance(body, dict): raise RunnerError("offline fixture body must be a dict or string")
        body = dict(body); body["id"] = request_id
        return serialize_jsonrpc(body)

    def post(self, payload):
        method, request_id = payload.get("method"), payload.get("id")
        if method == "initialize":
            result = {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "offline-fixture", "version": "fixture"}}
            return 200, serialize_jsonrpc({"jsonrpc": "2.0", "id": request_id, "result": result})
        if method != "tools/call": raise RunnerError(f"offline transport cannot serve {method!r}")
        params = payload.get("params") or {}; args = params.get("arguments") or {}
        bucket = self.fixture.get("accounts", {}).get(args.get("account_id")) or {}
        key = {"settlement.account": "account", "settlement.ledger": "ledger"}.get(params.get("name"))
        if key is None or key not in bucket:
            err = {"code": -32602, "message": f"no fixture response for {params.get('name')} account={args.get('account_id')}"}
            return 200, serialize_jsonrpc({"jsonrpc": "2.0", "id": request_id, "error": err})
        return 200, self._body_bytes(bucket[key], request_id)


class GatewayClient:
    """JSON-RPC 2.0 client; enforces the read-only surface before any I/O."""
    def __init__(self, transport, endpoint, calls):
        self.transport, self.endpoint, self.calls = transport, endpoint, calls
        self._next_id, self.server_info = 0, None

    def _exchange(self, name, method, request):
        started = time.monotonic()
        request_bytes = serialize_jsonrpc(request)
        status, resp_bytes = self.transport.post(request)
        obj = parse_response_body(resp_bytes)
        if obj.get("id") != request.get("id"):
            raise RunnerError(f"JSON-RPC response id mismatch for {method}")
        record = {"tool": name, "method": method, "status": status, "jsonrpc_id": request.get("id"),
                  "elapsed_ms": round((time.monotonic() - started) * 1000, 2), "request_body": request_bytes.decode("utf-8"),
                  "request_sha256": sha256_hex(request_bytes), "response_body": resp_bytes.decode("utf-8"),
                  "response_sha256": sha256_hex(resp_bytes)}
        return record, obj

    def initialize(self):
        self._next_id += 1
        request = {"jsonrpc": "2.0", "id": self._next_id, "method": "initialize",
                   "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {},
                              "clientInfo": CLIENT_INFO}}
        record, obj = self._exchange(None, "initialize", request)
        if "error" in obj or not isinstance(obj.get("result"), dict):
            raise RunnerError(f"MCP initialize failed: {json.dumps(obj)[:300]}")
        result = obj["result"]
        self.server_info = {"protocolVersion": result.get("protocolVersion"), "self_reported": True,
                            "serverInfo": result.get("serverInfo")}
        self.calls.append({**record, "ok": True, "error": None, "payload": None})

    def call_tool(self, tool, arguments, request_id=None):
        validate_tool_name(tool)
        if tool == "settlement.account" and arguments.get("mode") != "balance":
            raise ToolNotAllowed("settlement.account is only allowed with mode=balance (read-only)")
        if tool == "settlement.ledger" and set(arguments) != {"account_id"}:
            raise ToolNotAllowed("settlement.ledger accepts only account_id")
        if request_id is None:
            self._next_id += 1
            request_id = self._next_id
        # Reusing read1's id for read2 makes both requests byte-identical, so byte-level
        # read-stability comparison is meaningful.
        request = {"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                   "params": {"name": tool, "arguments": arguments}}
        record, obj = self._exchange(tool, "tools/call", request)
        record["arguments"] = arguments
        result, payload = obj.get("result"), None
        if "error" in obj:
            record["error"] = f"jsonrpc error {obj['error'].get('code')}: {obj['error'].get('message')}"
        elif not isinstance(result, dict) or result.get("isError") is True:
            record["error"] = "result missing or tool reported isError=true"
        else:
            payload, record["error"] = extract_tool_payload(result)
        record["ok"] = record.get("error") is None
        record["payload"] = payload if record["ok"] else None
        self.calls.append(record)
        return record


def verify_account(client, account, rows):
    client.call_tool("settlement.account", {"account_id": account, "mode": "balance"})
    reads = [client.call_tool("settlement.ledger", {"account_id": account})]
    reads.append(client.call_tool("settlement.ledger", {"account_id": account},
                                  request_id=reads[0]["jsonrpc_id"]))
    both_ok = reads[0]["ok"] and reads[1]["ok"]
    stable = both_ok and reads[0]["response_sha256"] == reads[1]["response_sha256"]
    status = PASS if stable else (FAIL if both_ok else UNVER)
    reason = None if stable else ("two consecutive reads returned different bytes" if both_ok
                                  else "one or both ledger reads failed")
    rows.append(row("read_stability", account, status, reason=reason))
    payload = reads[0]["payload"]
    entries = payload.get("entries") if isinstance(payload, dict) else None
    schema_ok = isinstance(entries, list) and payload.get("account_id") == account
    reason = None if schema_ok else (f"ledger payload unavailable or malformed: "
                                     f"{reads[0].get('error') or 'entries not a list / account_id mismatch'}")
    rows.append(row("ledger_schema", account, PASS if schema_ok else FAIL, reason=reason))
    return payload if schema_ok else None


def merge_entries(ledgers):
    """Merge per-account views into a digest-keyed index; same digest across views must
    carry identical CHAIN_FIELDS (direction/counterparty are per-view and excluded).
    Returns (index, conflict_rows, loose)."""
    index, conflicts, loose = {}, [], []
    for account, payload in ledgers.items():
        if payload is None: continue
        for entry in payload.get("entries") or []:
            digest = entry.get("digest") if isinstance(entry, dict) else None
            if not isinstance(digest, str) or not digest:
                loose.append((account, entry)); continue
            item = index.get(digest)
            if item is None:
                index[digest] = {"entry": entry, "views": {account}, "first": account}
                continue
            item["views"].add(account)
            differing = [f for f in CHAIN_FIELDS if item["entry"].get(f) != entry.get(f)]
            if differing:
                conflicts.append(row("cross_view_consistency", digest, FAIL,
                                     reason="same digest observed with differing fields across views",
                                     detail={"fields": differing, "views": sorted(item["views"])}))
    return index, conflicts, loose


def check_chain(index, loose, rows):
    roots = [dg for dg, item in index.items() if item["entry"].get("prev_hash") == GENESIS]
    child_counts = {}
    for digest, item in sorted(index.items()):
        entry, prev, views = item["entry"], item["entry"].get("prev_hash"), item["views"]
        target = f"{entry.get('tx_id') or '?'}#{digest[:12]}"
        if prev == GENESIS:
            rows.append(row("chain_link", target, PASS, detail={"anchor": GENESIS, "views": sorted(views)}))
        elif isinstance(prev, str) and prev in index:
            child_counts[prev] = child_counts.get(prev, 0) + 1
            parent = f"{index[prev]['entry'].get('tx_id') or '?'}#{prev[:12]}"
            rows.append(row("chain_link", target, PASS, detail={"parent": parent, "views": sorted(views)}))
        else:
            rows.append(row("chain_link", target, FAIL, detail={"prev_hash": prev, "views": sorted(views)},
                            reason="prev_hash matches neither GENESIS nor any digest observed in the queried views (broken link, or the chain advanced into accounts this pilot does not read)"))
    for account, entry in loose:
        prev = entry.get("prev_hash") if isinstance(entry, dict) else None
        target = f"{account}:{(entry.get('tx_id') if isinstance(entry, dict) else None) or '?'}"
        resolved = prev == GENESIS or (isinstance(prev, str) and prev in index)
        rows.append(row("chain_link", target, PASS if resolved else FAIL, detail={"prev_hash": prev},
                        reason=None if resolved else "no usable digest; prev_hash does not resolve"))
        rows.append(row("digest_recompute", target, UNVER, reason="digest missing or not a string" if isinstance(entry, dict) else "entry is not an object"))
    if len(roots) == 1:
        rows.append(row("chain_root", GENESIS, PASS, detail={"root_digest": roots[0]}))
    else:
        reason = ("no observed entry anchors to GENESIS; chain root missing from all views" if not roots
                  else f"{len(roots)} entries claim GENESIS (forked root)")
        rows.append(row("chain_root", GENESIS, FAIL, reason=reason,
                        detail=None if not roots else {"digests": sorted(roots)}))
    for prev, count in sorted(child_counts.items()):
        if count > 1: rows.append(row("chain_fork", f"#{prev[:12]}", FAIL, reason=f"{count} entries share the same prev_hash (fork)"))
    for digest, item in sorted(index.items()):
        rows.append(digest_row(item["entry"], digest, sorted(item["views"]), item["first"]))


def load_reference(path):
    """The digests the gateway maintainer published for the fixture ledger
    (google-agentic-commerce/a2a-x402#198, comment 7313709095, 2026-12-01)."""
    reference_path = Path(path)
    if not reference_path.is_file(): raise RunnerError(f"reference file not found: {reference_path}")
    try: reference = json.loads(reference_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RunnerError(f"reference file is not valid JSON: {exc}") from exc
    entries = reference.get("entries") if isinstance(reference, dict) else None
    if not isinstance(entries, list) or not entries or not all(
            isinstance(item, dict) and isinstance(item.get("tx_id"), str) and isinstance(item.get("digest"), str)
            for item in entries):
        raise RunnerError('reference file must be {"entries": [{"tx_id": ..., "digest": ...}, ...], "chain_tail": ...}')
    return reference


def check_reference(index, reference, rows):
    """Compare the observed entries with the maintainer's published list. These rows only say whether an
    entry changed; the digest recomputation above never reads the list, so it stays independent."""
    observed = {}
    for digest, item in index.items():
        tx_id = item["entry"].get("tx_id")
        if isinstance(tx_id, str): observed.setdefault(tx_id, set()).add(digest)
    published = sorted(reference["entries"], key=lambda item: item["tx_id"])
    for item in published:
        tx_id, expected = item["tx_id"], item["digest"]
        seen = observed.get(tx_id)
        if not seen:
            rows.append(row("reference_digest", tx_id, FAIL, detail={"published": expected},
                            reason="entry in the maintainer's published list was not observed in the queried views"))
        elif seen == {expected}:
            rows.append(row("reference_digest", tx_id, PASS, detail={"published": expected}))
        else:
            rows.append(row("reference_digest", tx_id, FAIL, detail={"published": expected, "observed": sorted(seen)},
                            reason="observed digest differs from the one the maintainer published"))
    extra = sorted(set(observed) - {item["tx_id"] for item in published})
    if extra:
        rows.append(row("reference_entries", "#beyond", FAIL, detail={"tx_ids": extra},
                        reason="entries observed beyond the maintainer's published list (the ledger grew or changed)"))
    tail = reference.get("chain_tail")
    if not isinstance(tail, str):
        rows.append(row("reference_tail", "#tail", UNVER, reason="reference lists no chain tail"))
    elif tail in index:
        rows.append(row("reference_tail", f"#{tail[:12]}", PASS))
    else:
        rows.append(row("reference_tail", f"#{tail[:12]}", FAIL,
                        reason="chain tail published by the maintainer was not observed"))


def digest_row(entry, digest, views, first_view):
    target = f"{entry.get('tx_id') or '?'}#{digest[:12]}"
    problems = []
    if entry.get("ts") is None: problems.append("ts is null or missing (pre-fix entry: ts was not persisted or echoed)")
    for field in ("prev_hash", "unit", "reason", "counterparty"):
        if entry.get(field) is None: problems.append(f"field not observable: {field}")
    direction, amount = entry.get("direction"), amount_to_canonical(entry.get("amount"))
    if direction not in ("in", "out"): problems.append(f"direction {direction!r} not in/out; from/to cannot be derived")
    if amount is None: problems.append("amount cannot be canonicalized to a decimal string")
    if problems:
        return row("digest_recompute", target, UNVER, detail={"views": views}, reason="; ".join(problems))
    frm, to = (first_view, entry["counterparty"]) if direction == "out" else (entry["counterparty"], first_view)
    preimage = canonical_preimage(entry.get("prev_hash"), frm, to, amount, entry.get("unit"), entry.get("reason"), entry.get("ts"))
    recomputed = sha256_hex(preimage.encode("utf-8"))
    detail = {"recomputed": recomputed, "views": views}
    if not HEX64.fullmatch(digest):
        return row("digest_recompute", target, FAIL, detail={**detail, "stored": digest}, reason="stored digest is not 64-hex")
    if recomputed == digest: return row("digest_recompute", target, PASS, detail=detail)
    return row("digest_recompute", target, FAIL, detail={**detail, "stored": digest, "preimage": preimage},
               reason="recomputed digest differs from stored digest")


def build_evidence(mode, fixture_sha, endpoint_label, rows, calls, errors, server_info,
                   started_iso, elapsed_ms):
    counts = {PASS: 0, FAIL: 0, UNVER: 0}
    for item in rows: counts[item["status"]] += 1
    verdict = "PASS" if counts[FAIL] == 0 and not errors else "FAIL"
    return {"schema": SCHEMA, "run_id": f"a2a-readonly-{started_iso.replace(':', '').replace('-', '')}",
            "started_utc": started_iso, "finished_utc": utc_now_iso(), "endpoint": endpoint_label,
            "mode": mode, "offline_fixture_sha256": fixture_sha, "program_version": VERSION,
            "program_sha256": sha256_hex(Path(__file__).read_bytes()), "writes_attempted": False,
            "tool_whitelist": sorted(ALLOWED_TOOLS), "server_info": server_info,
            "elapsed_ms": elapsed_ms, "calls": calls, "checks": rows, "errors": errors,
            "summary": {"pass": counts[PASS], "fail": counts[FAIL], "unverifiable": counts[UNVER],
                        "total_calls": len(calls), "verdict": verdict}}


def run(args):
    started_iso, started_mono = utc_now_iso(), time.monotonic()
    rows, calls, errors = [], [], []
    mode, fixture_sha, server_info = "live", None, None
    endpoint_label = args.endpoint
    try:
        if args.offline_fixture:
            fixture_path = Path(args.offline_fixture)
            if not fixture_path.is_file(): raise RunnerError(f"offline fixture not found: {fixture_path}")
            raw = fixture_path.read_bytes()
            try: fixture = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RunnerError(f"offline fixture is not valid JSON: {exc}") from exc
            if not isinstance(fixture, dict) or not isinstance(fixture.get("accounts"), dict):
                raise RunnerError('offline fixture must be {"accounts": {...}}')
            mode, fixture_sha = "offline-fixture", sha256_hex(raw)
            endpoint_label, transport = fixture.get("endpoint") or "offline-fixture", OfflineTransport(fixture)
        else:
            validate_endpoint(args.endpoint)
            transport = HttpTransport(args.endpoint)
        client = GatewayClient(transport, endpoint_label, calls)
        client.initialize(); server_info = client.server_info
        ledgers = {account: verify_account(client, account, rows) for account in DEFAULT_ACCOUNTS}
        index, conflicts, loose = merge_entries(ledgers)
        rows.extend(conflicts)
        check_chain(index, loose, rows)
        if args.reference:
            try:
                check_reference(index, load_reference(args.reference), rows)
            except RunnerError as exc:   # the comparison is missing, not wrong: keep the chain checks and say so
                rows.append(row("reference_digest", "#reference", UNVER, reason=str(exc)))
    except RunnerError as exc: errors.append(str(exc))
    elapsed_ms = round((time.monotonic() - started_mono) * 1000, 2)
    evidence = build_evidence(mode, fixture_sha, endpoint_label, rows, calls, errors,
                              server_info, started_iso, elapsed_ms)
    code = 2 if errors else (1 if any(r["status"] == FAIL for r in rows) else 0)
    return evidence, code


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="A2A-X402 #198 read-only settlement-ledger verifier")
    parser.add_argument("--out", required=True, help="evidence package JSON path")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="gateway MCP endpoint")
    parser.add_argument("--offline-fixture", default=None, help="local response file replacing the network (tests/drills)")
    parser.add_argument("--reference", default=None,
                        help="digests published by the gateway maintainer; adds rows comparing the observed entries with them")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        evidence, code = run(args)
    except Exception as exc:  # unexpected bug: report as program error, never exit 1
        evidence = build_evidence("error", None, args.endpoint, [], [], [f"unexpected program error: {exc!r}"], None, utc_now_iso(), 0.0)
        code = 2
    out_path = Path(args.out)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True); out_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"evidence write failed: {exc}", file=sys.stderr); return 2
    summary = evidence["summary"]
    print(f"a2a_readonly_check {VERSION}: verdict={summary['verdict']} pass={summary['pass']} "
          f"fail={summary['fail']} unverifiable={summary['unverifiable']} calls={summary['total_calls']}")
    for item in evidence["checks"]:
        if item["status"] != PASS: print(f"  [{item['status']}] {item['check']} {item['target']}: {item.get('reason', '')}")
    print(f"evidence: {out_path.resolve()}")
    return code


if __name__ == "__main__":
    sys.exit(main())
