#!/usr/bin/env python3
"""The original text of GitHub issue threads, kept verbatim so verbatim_recall can quote what was actually written.

Why: commitments and answers from counterpart maintainers live in issue threads (e.g. the A2A pilot terms). They
were being recalled from notes, or not at all. This stores the issue body and every comment as written — with
author and time — and refreshes only what is new. Read-only against GitHub through the `gh` CLI (its own login).

Usage:
  python -I ops/verbatim_github.py sync                       refresh every tracked issue
  python -I ops/verbatim_github.py track owner/repo#number …  start tracking issues
  python -I ops/verbatim_github.py search "<query>" [--top 5] [--min-coverage 0.6]
  python -I ops/verbatim_github.py show owner/repo#number [--last 5]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

CACHE_DIR = Path.home() / ".claude" / ".cache" / "verbatim" / "github"
DEFAULT_TRACKED = [
    "google-agentic-commerce/a2a-x402#198",
    "alexshpunt/explicit-edit-benchmark#212",
    "chunxiaoxx/nautilus-compass#66",
    "vectorize-io/hindsight#5584",
    "xerj-org/xerj#1138",
    "EverMind-AI/EverOS#504",
    "punkpeye/awesome-mcp-servers#14065",
    "XiaomingX/awesome-ai-memory#19",
    "clawdbot-ai/awesome-openclaw-skills-zh#43",
    "e2b-dev/awesome-ai-agents#923",
]
REF = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")


class GitHubError(Exception):
    """Talking to GitHub failed. The message never contains credentials (the `gh` CLI holds them)."""


def parse_ref(ref: str) -> tuple[str, str, int]:
    found = REF.match(ref.strip())
    if not found:
        raise GitHubError(f"not an issue reference (owner/repo#number): {ref!r}")
    return found.group(1), found.group(2), int(found.group(3))


def _gh(path: str):
    result = subprocess.run(["gh", "api", path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if result.returncode != 0:
        raise GitHubError(f"gh api failed for {path.split('?')[0]}: {(result.stderr or '').strip()[:160]}")
    return json.loads(result.stdout)


def cache_path(ref: str) -> Path:
    owner, repo, number = parse_ref(ref)
    return CACHE_DIR / f"{owner}--{repo}--{number}.json"


def load_issue(ref: str) -> dict:
    path = cache_path(ref)
    if not path.is_file():
        return {"issue": None, "comments": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"issue": None, "comments": []}


def save_issue(ref: str, issue: dict | None, comments: list[dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = cache_path(ref).with_suffix(".tmp")
    tmp.write_text(json.dumps({"ref": ref, "issue": issue, "comments": comments}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_path(ref))


def _registry_path() -> Path:
    return CACHE_DIR / "threads.json"


def tracked() -> list[str]:
    path = _registry_path()
    if path.is_file():
        try:
            return list(json.loads(path.read_text(encoding="utf-8")).get("threads") or [])
        except (OSError, ValueError):
            pass
    return list(DEFAULT_TRACKED)


def _save_tracked(refs: list[str]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _registry_path().write_text(json.dumps({"threads": refs}, ensure_ascii=False, indent=1), encoding="utf-8")


def track(refs) -> list[str]:
    current = tracked()
    for ref in refs:
        parse_ref(ref)                                  # refuses anything that is not owner/repo#number
        if ref not in current:
            current.append(ref)
    _save_tracked(current)
    return current


def as_turns(ref: str, issue: dict, comments: list[dict], me: str) -> list[dict]:
    """The issue body is line 0, each comment the next line. Outbound only when the author is our own login."""
    turns = []
    rows = [dict(issue or {}, id=issue or {"id": None}, kind="issue")] + [dict(c, kind="comment") for c in comments]
    for number, row in enumerate(rows):
        author = (row.get("user") or {}).get("login") or "?"
        body = (row.get("body") or "").strip()
        header = f"[{row['kind']}] {issue.get('title', '')}" if number == 0 else f"[comment on] {issue.get('title', '')}"
        turns.append({"src": f"github:{ref}", "line": number, "ts": row.get("created_at") or "",
                      "role": "outbound" if author.lower() == me.lower() else "inbound",
                      "msg_id": str(row.get("id") or (issue or {}).get("id") or ""), "author": author,
                      "text": f"{header}\nBy: {author} at {row.get('created_at', '')}\n\n{body}"})
    return turns


def sync(gh=None, me: str | None = None) -> dict:
    """Refresh every tracked issue: list its comments, fetch what is new (and the issue body once)."""
    gh = gh or _gh
    me = me or _whoami(gh)
    stats = {"threads": 0, "new_messages": 0, "failed": 0, "unchanged": 0}
    for ref in tracked():
        owner, repo, number = parse_ref(ref)
        try:
            comments: list[dict] = []
            for page in (1, 2, 3):                      # up to 300 comments; enough for every thread we track
                chunk = gh(f"repos/{owner}/{repo}/issues/{number}/comments?per_page=100&page={page}")
                comments.extend(chunk)
                if len(chunk) < 100:
                    break
            cached = load_issue(ref)
            known = {str(c.get("id")) for c in cached["comments"]}
            fresh = [c for c in comments if str(c.get("id")) not in known]
            if not fresh and cached["issue"]:
                stats["unchanged"] += 1
                continue
            issue = cached["issue"] or gh(f"repos/{owner}/{repo}/issues/{number}")
            save_issue(ref, issue, cached["comments"] + fresh if cached["comments"] else comments)
            stats["new_messages"] += len(fresh) + (0 if cached["issue"] else 1)
        except (GitHubError, OSError, ValueError, KeyError, TypeError):
            stats["failed"] += 1
    stats["threads"] = len(tracked())
    return stats


def _whoami(gh) -> str:
    try:
        return str((gh("user") or {}).get("login") or "")
    except (GitHubError, OSError, ValueError):
        return ""


def all_turns(me: str = "") -> list[dict]:
    """Every cached issue body and comment as a turn. Reads the cache only."""
    turns: list[dict] = []
    for ref in tracked():
        cached = load_issue(ref)
        if cached["issue"] or cached["comments"]:
            turns.extend(as_turns(ref, cached["issue"] or {}, cached["comments"], me or (cached.get("me") or "")))
    return sorted(turns, key=lambda turn: (turn["ts"], turn["src"], turn["line"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The original text of GitHub issue threads, kept verbatim for recall.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync")
    follow = commands.add_parser("track")
    follow.add_argument("refs", nargs="+")
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--top", type=int, default=5)
    find.add_argument("--min-coverage", type=float, default=0.0)
    show = commands.add_parser("show")
    show.add_argument("ref")
    show.add_argument("--last", type=int, default=5)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.command == "track":
        print("tracked:", ", ".join(track(args.refs)))
        return 0
    if args.command == "sync":
        stats = sync()
        print("github sync: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        return 0 if not stats["failed"] else 1
    turns = all_turns()
    if args.command == "show":
        mine = [t for t in turns if t["src"] == f"github:{args.ref}"][-args.last:]
        for turn in mine:
            print(f"[{turn['ts']}] {turn['role']} · {turn['src']}:{turn['line']} · {turn['author']}")
            print(turn["text"])
            print()
        return 0 if mine else 1
    spec = importlib.util.spec_from_file_location("compass_verbatim_recall", Path(__file__).with_name("verbatim_recall.py"))
    recall = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recall)
    hits = recall.search(turns, args.query, top=args.top, min_coverage=args.min_coverage)
    print(f"github verbatim · {len(turns)} entries from {len(tracked())} issues · hits: {len(hits)}")
    for hit in hits:
        print(f"[{hit['ts']}] {hit['role']} · {hit['src']}:{hit['line']} · {hit['author']} · coverage {hit.get('coverage', 1):.2f}")
        print(hit["text"][:800])
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
