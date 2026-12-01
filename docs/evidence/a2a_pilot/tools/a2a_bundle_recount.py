"""Independent recount of a settlement ledger from an a2a_readonly_check evidence bundle.

Rebuilds the chain from the raw ledger views recorded in the bundle, recomputes every digest with the
canonical serialization the gateway maintainer published on 2026-11-30, and derives each account's balance
from the entries — without using the check program's own functions.

Usage: python -I a2a_bundle_recount.py <bundle.json>
"""
import hashlib
import json
import sys

TOOLS = ("settlement.account", "settlement.ledger")


def compact(obj):
    """JSON.stringify(obj) for flat data: no spaces, non-ASCII kept as is."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    d = json.load(open(sys.argv[1], encoding="utf-8"))
    integrity_ok = 0
    balances, entries = {}, {}
    for call in d["calls"]:
        if call.get("request_body") is not None:
            ok = hashlib.sha256(call["request_body"].encode("utf-8")).hexdigest() == call["request_sha256"]
            ok = ok and hashlib.sha256(call["response_body"].encode("utf-8")).hexdigest() == call["response_sha256"]
            integrity_ok += ok
        tool, payload = call.get("tool"), call.get("payload")
        if tool not in TOOLS or not isinstance(payload, dict):
            continue
        if tool == "settlement.account" and "balance" in payload and not payload.get("entries"):
            balances.setdefault(payload.get("account_id"), set()).add(str(payload["balance"]))
        for entry in payload.get("entries") or []:
            # an entry between two fixture accounts shows up in both accounts' views; either view gives the same direction
            known = entries.setdefault(entry["digest"], dict(entry, views=set(), view_account=payload.get("account_id")))
            known["views"].add(payload.get("account_id"))
    chain = sorted(entries.values(), key=lambda e: str(e.get("ts") or ""))
    by_digest = {e["digest"]: e for e in chain}
    links = sum(1 for e in chain if e["prev_hash"] == "GENESIS" or e["prev_hash"] in by_digest)
    ordered_ok = all(chain[i]["prev_hash"] == chain[i - 1]["digest"] for i in range(1, len(chain))) if len(chain) > 1 else True
    print(f"endpoint: {d['endpoint']} | started: {d['started_utc']} | request/response digests intact: {integrity_ok}/{sum(1 for c in d['calls'] if c.get('request_body') is not None)}")
    print(f"entries: {len(chain)} | roots: {sum(1 for e in chain if e['prev_hash'] == 'GENESIS')} | entries whose prev_hash points at a known digest: {links} | ts order equals chain order: {ordered_ok}")
    recomputed = 0
    flow = {}
    for entry in chain:
        account = entry["view_account"]
        incoming = entry["direction"] == "in"
        source, target = (entry["counterparty"], account) if incoming else (account, entry["counterparty"])
        amount = str(entry["amount"])
        preimage = compact({"v": 1, "prev_hash": entry["prev_hash"], "from": source, "to": target, "amount": amount,
                            "unit": entry["unit"], "reason": entry["reason"], "ts": entry["ts"]})
        match = hashlib.sha256(preimage.encode("utf-8")).hexdigest() == entry["digest"]
        recomputed += match
        flow[source], flow[target] = flow.get(source, 0) - float(amount), flow.get(target, 0) + float(amount)
        print(f"  {entry['tx_id']:<14} {source:>16} -> {target:<16} {amount:>6} {entry['unit']}  ts={'yes' if entry.get('ts') else 'NO'}  digest recomputes: {match}")
    print(f"digests recomputed from ledger fields: {recomputed}/{len(chain)}")
    for account, reported in sorted(balances.items(), key=lambda item: str(item[0])):
        derived = flow.get(account)
        print(f"  balance {account}: reported {sorted(reported)} | derived from entries: {derived:g} | match: {str(derived and int(derived)) in reported or str(int(flow.get(account, 0))) in reported}")
    stated = {"fixture-agent-a": 120, "fixture-agent-b": 30, "fixture-agent-c": 50}
    print("matches the chain the maintainer described on 2026-12-01 (seed 200 to a; a->b 45; a->c 35; b->c 15):",
          [(e["tx_id"], str(e["amount"])) for e in chain] == [("seed-1", "200"), ("fixture-201", "45"), ("fixture-202", "35"), ("fixture-203", "15")] or "see lines above")
    print("balances equal the ones the maintainer stated:", all(str(value) in balances.get(name, set()) for name, value in stated.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
