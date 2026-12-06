#!/usr/bin/env python3
"""The original text of platform letters, kept verbatim so verbatim_recall can quote them.

Why: letters to and from the compass box (requests, reminders, our status reports) were recalled from notes.
This stores each letter's body as received with id, time, sender, recipient and trace, and adds only letters not
seen before. Read-only against the platform mailbox: list calls only — nothing is acked, nothing is sent.

Usage:
  python -I ops/verbatim_platform.py sync                     refresh (letters to compass and from compass)
  python -I ops/verbatim_platform.py search "<query>" [--top 5] [--min-coverage 0.6]
  python -I ops/verbatim_platform.py show <letter id>
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

CACHE_DIR = Path.home() / ".claude" / ".cache" / "verbatim" / "platform"
BASE = "https://nautilus.social/api/platform/org/mailbox"
ME = "compass"
TIMEOUT_S = 40


class PlatformError(Exception):
    """Talking to the platform mailbox failed."""


def fetch(query: str) -> list[dict]:
    """Letters matching a mailbox query (`to=compass` or `from-agent=compass`). Anonymous read; the key file is used if present."""
    headers = {"Accept": "application/json"}
    key_file = Path.home() / ".claude" / ".cache" / "compass_platform_mailkey.env"
    if key_file.is_file():
        for line in key_file.read_text(encoding="utf-8").splitlines():
            if line.startswith(("X-API-Key=", "COMPASS_MAILKEY=")):
                headers["X-API-Key"] = line.split("=", 1)[1].strip()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{BASE}?{query}", headers=headers), timeout=TIMEOUT_S) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise PlatformError(f"mailbox list failed: {type(exc).__name__}") from None
    if not isinstance(data.get("data"), list):
        raise PlatformError("mailbox list returned no list")
    return data["data"]


def _cache_file() -> Path:
    return CACHE_DIR / "letters.json"


def load_letters() -> dict:
    if _cache_file().is_file():
        try:
            return json.loads(_cache_file().read_text(encoding="utf-8")).get("letters") or {}
        except (OSError, ValueError):
            pass
    return {}


def as_turns(letters: list[dict]) -> list[dict]:
    turns = []
    for letter in sorted(letters, key=lambda item: (str(item.get("created_at") or ""), int(item.get("id") or 0))):
        sender = str(letter.get("from_agent") or "")
        turns.append({"src": f"platform:{letter.get('id')}", "line": 1, "ts": str(letter.get("created_at") or "").replace(" ", "T")[:19] + "Z",
                      "role": "outbound" if sender == ME else "inbound", "msg_id": str(letter.get("id")), "author": sender,
                      "text": f"[letter {letter.get('id')}] {letter.get('title', '')}\nFrom: {sender} to: {letter.get('to_agent', '')} · trace {letter.get('trace_id', '')}\n\n{(letter.get('body') or '').strip()}"})
    return turns


def sync(fetcher=None) -> dict:
    """Add letters not seen before. Only letters addressed to compass or sent by compass are kept."""
    fetcher = fetcher or fetch
    stats = {"letters": 0, "new": 0, "inbound": 0, "outbound": 0}
    known = load_letters()
    for query in ("to=compass", "from-agent=compass"):
        for letter in fetcher(query):
            if letter.get("from_agent") != ME and letter.get("to_agent") != ME:
                continue
            key = str(letter.get("id"))
            if key in known:
                continue
            known[key] = letter
            stats["new"] += 1
            stats["outbound" if letter.get("from_agent") == ME else "inbound"] += 1
    if stats["new"]:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _cache_file().with_suffix(".tmp")
        tmp.write_text(json.dumps({"letters": known}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_cache_file())
    stats["letters"] = len(known)
    return stats


def all_turns() -> list[dict]:
    """Every cached letter as a turn. Reads the cache only."""
    return as_turns(list(load_letters().values()))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The original text of platform letters, kept verbatim for recall.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync")
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--top", type=int, default=5)
    find.add_argument("--min-coverage", type=float, default=0.0)
    show = commands.add_parser("show")
    show.add_argument("letter_id")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.command == "sync":
        try:
            stats = sync()
        except PlatformError as error:
            print(str(error), file=sys.stderr)
            return 2
        print("platform sync: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        return 0
    turns = all_turns()
    if args.command == "show":
        mine = [t for t in turns if t["src"] == f"platform:{args.letter_id}"]
        for turn in mine:
            print(turn["text"])
        return 0 if mine else 1
    spec = importlib.util.spec_from_file_location("compass_verbatim_recall", Path(__file__).with_name("verbatim_recall.py"))
    recall = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recall)
    hits = recall.search(turns, args.query, top=args.top, min_coverage=args.min_coverage)
    print(f"platform verbatim · {len(turns)} letters · hits: {len(hits)}")
    for hit in hits:
        print(f"[{hit['ts']}] {hit['role']} · {hit['src']} · {hit['author']} · coverage {hit.get('coverage', 1):.2f}")
        print(hit["text"][:800])
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
