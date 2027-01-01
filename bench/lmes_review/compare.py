"""Compare a fresh run with saved ranks. Equality cannot prove execution or identity."""
from pathlib import Path
import json
import sys
import hashlib


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def read(path, pin=None):
    data = path.read_bytes()
    if pin:
        require(hashlib.sha256(data).hexdigest() == pin, "changed reference")
    return json.loads(data)


def diff(fresh, ref):
    require(len(fresh) == len(ref) == 12, "expected twelve results")
    actual = {row["id"]: row for row in fresh}
    require(len(actual) == 12 and set(actual) == {q["id"] for q in ref}, "question set mismatch")
    differences = {}
    for method in ("session", "window", "routed"):
        changes = []
        for q in ref:
            obs = actual[q["id"]][method]
            expected = q["routed"] if method == "window" and q["window"] is None else q[method]
            require(isinstance(obs, list) and len(obs) == 5 and all(type(s) is str for s in obs),
                    "invalid ranked sessions")
            if obs != expected:
                changes.append(q["id"])
        differences[method] = changes
    return differences


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python compare.py fresh.json")
    here = Path(__file__).resolve().parent
    ref = read(here / "rankings.json", "3402fcd8a97a23e8bf4e08a84157cfec558a3cbd3a12f331ffcec808128228bf")
    run = read(Path(sys.argv[1]))
    require(run["data"] == "08d8dad4be43ee2049a22ff5674eb86725d0ce5ff434cde2627e5e8e7e117894", "dataset mismatch")
    require(run["weights"] == "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38", "weights mismatch")
    require(run["code"] == hashlib.sha256((here / "replay.py").read_bytes()).hexdigest(), "runner mismatch")
    changes = diff(run["rows"], ref)
    print(json.dumps({"mismatch_ids":changes, "questions":12, "provenance_verified":False}))
    if any(changes.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
