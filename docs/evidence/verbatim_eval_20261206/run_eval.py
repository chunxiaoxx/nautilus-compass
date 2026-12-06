"""Verbatim recall eval (2026-12-06): pre-registered questions with the words the right hit must contain.

Each question names the source its answer lives in. The runner searches that source only, then all sources, and
records whether a hit containing the expected words is in the top 3. Reads caches only; never the network.
Usage: python -I run_eval.py <repo root>   (repo root = where ops/ lives)
"""
import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vr = load("compass_verbatim_recall_eval", ROOT / "ops" / "verbatim_recall.py")
sources = {
    "sessions": vr.build_index(vr.project_name_for(ROOT))[0],
    "mail": load("compass_verbatim_mail_eval", ROOT / "ops" / "verbatim_mail.py").all_turns(),
    "github": load("compass_verbatim_github_eval", ROOT / "ops" / "verbatim_github.py").all_turns(),
    "platform": load("compass_verbatim_platform_eval", ROOT / "ops" / "verbatim_platform.py").all_turns(),
}
everything = [turn for turns in sources.values() for turn in turns]


def top(query, turns, limit=3):
    started = time.monotonic()
    hits = vr.search(turns, query, top=limit)
    return hits, (time.monotonic() - started) * 1000


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    rows, ok_own, ok_all, latencies = [], 0, 0, []
    for question in questions:
        own, ms = top(question["query"], sources[question["source"]])
        all_hits, ms_all = top(question["query"], everything)
        latencies.append(ms_all)
        rank_own = next((i + 1 for i, hit in enumerate(own) if question["expect"].lower() in hit["text"].lower()), None)
        rank_all = next((i + 1 for i, hit in enumerate(all_hits) if question["expect"].lower() in hit["text"].lower()), None)
        ok_own += rank_own is not None
        ok_all += rank_all is not None
        first = all_hits[0] if all_hits else {}
        rows.append({"id": question["id"], "source": question["source"], "query": question["query"], "expect": question["expect"],
                     "rank_in_own_source": rank_own, "rank_in_all_sources": rank_all,
                     "top1_in_all": f"{first.get('src', '')}:{first.get('line', '')}" if first else None,
                     "top1_text": (first.get("text") or "")[:160].replace("\n", " ")})
        print(f"{question['id']} [{question['source']:<8}] own={rank_own or '-'} all={rank_all or '-'} | {question['query'][:34]:<36} | top1: {(first.get('text') or '')[:70]!r}")
    summary = {"questions": len(questions), "hit_top3_own_source": ok_own, "hit_top3_all_sources": ok_all,
               "latency_ms_all_sources": {"median": round(sorted(latencies)[len(latencies) // 2]), "max": round(max(latencies))},
               "sizes": {name: len(turns) for name, turns in sources.items()}}
    print(json.dumps(summary, ensure_ascii=False))
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
