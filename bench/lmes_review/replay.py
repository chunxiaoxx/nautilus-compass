"""Recompute retrieval from local inputs before looking at the reference lists."""
import argparse
from collections import Counter, defaultdict
import hashlib
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import re
import time

DATA_SHA = "08d8dad4be43ee2049a22ff5674eb86725d0ce5ff434cde2627e5e8e7e117894"
WEIGHT_SHA = "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"
WINDOW_TYPES = {"single-session-user", "single-session-preference", "knowledge-update", "temporal-reasoning"}


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
    return h.hexdigest()


def sample(dataset):
    if sha(dataset) != DATA_SHA:
        raise ValueError("dataset revision mismatch")
    counts = Counter()
    for q in json.loads(dataset.read_bytes()):
        counts[q["question_type"]] += 1
        if counts[q["question_type"]] <= 2:
            yield q


def cosine(a, b):
    scale = math.sqrt(sum(x*x for x in a)) * math.sqrt(sum(y*y for y in b))
    return sum(x*y for x, y in zip(a, b)) / scale if scale else 0.0


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def rank(question, sessions, dates, encode, bm25):
    # No answer IDs, session IDs or question types reach the rankers.
    query = encode(question)
    docs, window_scores = [], []
    for turns, date in zip(sessions, dates, strict=True):
        prefix = f"[{date}] " if date else ""
        lines = [f"[{t.get('role', '?')}] {t.get('content', '')}" for t in turns]
        docs.append((prefix + "\n".join(lines))[:600])
        scores = (cosine(query, encode(prefix + "\n".join(lines[j:j+2])[:500]))
                  for j, t in enumerate(turns) if t.get("role") == "user")
        window_scores.append(max(scores, default=-math.inf))
    dense = [cosine(query, encode(doc)) for doc in docs]
    sparse = bm25([tokens(d) for d in docs]).get_scores(tokens(question))
    fusion = defaultdict(float)
    for scores in (dense, sparse):
        for n, i in enumerate(sorted(range(len(docs)), key=scores.__getitem__, reverse=True)[:50], 1):
            fusion[i] += 1 / (60 + n)
    return (sorted(fusion, key=fusion.get, reverse=True)[:5],
            sorted((i for i, v in enumerate(window_scores) if math.isfinite(v)),
                   key=window_scores.__getitem__, reverse=True)[:5])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--device", default="cpu", choices=("cpu", "mps", "cuda"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("use a new output file")
    questions = list(sample(args.dataset))
    if len(questions) != 12:
        parser.error("expected 12 questions")
    weights = args.model / "pytorch_model.bin"
    if not weights.is_file() or sha(weights) != WEIGHT_SHA or (args.model / "model.safetensors").exists():
        parser.error("expected pinned local BGE-M3 pytorch_model.bin without an alternate checkpoint")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    from rank_bm25 import BM25Okapi
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(str(args.model.resolve()), device=args.device,
                                local_files_only=True, trust_remote_code=False)
    model.max_seq_length = 512
    def encode(text):
        return model.encode(text, show_progress_bar=False).tolist()
    report = {"code": sha(Path(__file__)), "data": DATA_SHA, "weights": WEIGHT_SHA,
              "device": args.device, "versions": {k: version(k) for k in
                  ("torch", "sentence-transformers", "rank-bm25")}, "rows": []}
    for q in questions:
        start = time.monotonic()
        session, window = rank(q["question"], q["haystack_sessions"], q["haystack_dates"],
                               encode, BM25Okapi)
        if len(session) != 5 or len(window) != 5:
            raise ValueError("underfilled result")
        policy = window if q["question_type"] in WINDOW_TYPES else session
        row = {"id": q["question_id"], "seconds": round(time.monotonic()-start, 3)}
        for k, indices in (("session", session), ("window", window), ("routed", policy)):
            row[k] = [q["haystack_session_ids"][i] for i in indices]
        report["rows"].append(row)
        print(len(report["rows"]), "of 12", flush=True)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print("Saved fresh rankings. Use compare.py for a separate comparison.")


if __name__ == "__main__":
    main()
