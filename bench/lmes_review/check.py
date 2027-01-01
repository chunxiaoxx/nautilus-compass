"""python check.py [path/to/pinned/longmemeval_s] — local files only."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

def require(condition, message):
    if not condition:
        raise SystemExit(message)

source = Path(__file__).with_name("rankings.json").read_bytes()
require(hashlib.sha256(source).hexdigest() == "3402fcd8a97a23e8bf4e08a84157cfec558a3cbd3a12f331ffcec808128228bf", "changed ranking file")
cases = json.loads(source)
require(len(cases) == len({r["id"] for r in cases}) == 12, "invalid sample")
require(list(Counter(r["kind"] for r in cases).values()) == [2] * 6, "invalid composition")
if len(sys.argv) == 2:
    raw = Path(sys.argv[1]).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == "08d8dad4be43ee2049a22ff5674eb86725d0ce5ff434cde2627e5e8e7e117894", "dataset pin")
    data = json.loads(raw)
    selected = {}
    seen = Counter()
    for q in data:
        seen[q["question_type"]] += 1
        if seen[q["question_type"]] <= 2:
            selected[q["question_id"]] = q
    require(set(selected) == {r["id"] for r in cases}, "selection mismatch")
    for r in cases:
        q = selected[r["id"]]
        require(q["question_type"] == r["kind"] and r["support"] == q["answer_session_ids"], "annotation mismatch")
        for k in ("session", "routed", "label_fix_only", "window"):
            require(not (Counter(r[k] or []) - Counter(q["haystack_session_ids"])), "unknown session")
    print("Original dataset annotations and subset verified.")
else:
    print("Bundled ranking arithmetic only. Dataset unchecked.")
for r in cases:
    require((r["window"] is not None) == (r["kind"] in ("multi-session","single-session-assistant")), "missing run")
    require(r["routed"] == r["label_fix_only"], "different routed replay")
    if r["window"] is None:
        r["window"] = r["routed"]
for key in ("session", "routed", "window"):
    first = any5 = all5 = 0
    for r in cases:
        ranked, support = r[key], set(r["support"])
        require(len(ranked) == 5 and support, "bad rank or annotation")
        first += ranked[0] in support
        any5 += bool(support.intersection(ranked))
        all5 += support.issubset(ranked)
    print(key, "first", first, "any5", any5, "all5", all5, "out of", len(cases))
print("session lists differing from the label-fix-only reference:", sum(r["session"] != r["label_fix_only"] for r in cases))
