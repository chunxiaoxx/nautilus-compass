#!/usr/bin/env python3
"""The original text of email threads, kept verbatim so verbatim_recall can find what was actually written.

Why: "what did the other side say, and what did we answer" kept getting answered from memory cards or not at all.
This caches every message of the tracked threads as received — plain text, full body, with its Gmail message id
and time — and refreshes only what is new. Full addresses are never indexed (domain and first character only).

Credentials: the same files the outreach scripts use (~/.gmail-mcp/gcp-oauth.keys.json and credentials.json).
Read-only against Gmail: list, get. Nothing is sent, labelled or modified.

Usage:
  python -I ops/verbatim_mail.py sync [--days 30] [--threads ID ...]   refresh tracked threads; discover new partner threads
  python -I ops/verbatim_mail.py search "<query>" [--top 5] [--min-coverage 0.6] [--days N]   over the cache only
  python -I ops/verbatim_mail.py show <thread> [--last 5]             print a thread's original messages
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DIR = Path.home() / ".gmail-mcp"
CACHE_DIR = Path.home() / ".claude" / ".cache" / "verbatim" / "mail"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT_S = 40
MAX_NEW_IDS_PER_RUN = 80      # metadata calls per sync for mail not seen before; the rest waits for the next run (hourly)
ADDRESS = re.compile(r"([\w.+-])[\w.+-]*@([\w.-]+)")


class MailError(Exception):
    """Talking to Gmail failed. The message never contains credentials."""


class GmailAPI:
    """Read-only access with a fresh token: profile(), get(path, params)."""

    def __init__(self, keys: dict, creds: dict):
        self._headers = self._authenticate(keys, creds)

    @staticmethod
    def _authenticate(keys, creds):
        request = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=urllib.parse.urlencode({"client_id": keys["client_id"], "client_secret": keys["client_secret"],
                                         "refresh_token": creds["refresh_token"], "grant_type": "refresh_token"}).encode())
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                token = json.loads(response.read())["access_token"]
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            raise MailError(f"Gmail token request failed: {type(exc).__name__}") from None
        return {"Authorization": "Bearer " + token}

    def profile(self):
        return self.get("/profile")

    def get(self, path, params=None):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=self._headers), timeout=TIMEOUT_S) as response:
                return json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            exc.read()
            raise MailError(f"Gmail answered HTTP {exc.code} for {path.split('?')[0]}") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise MailError(f"Gmail request failed: {type(exc).__name__}") from None


def default_api():
    keys = json.loads((DIR / "gcp-oauth.keys.json").read_text(encoding="utf-8"))["installed"]
    creds = json.loads((DIR / "credentials.json").read_text(encoding="utf-8"))
    return GmailAPI(keys, creds)


def _text_parts(payload: dict, out: list) -> None:
    mime, data = payload.get("mimeType", ""), (payload.get("body") or {}).get("data")
    if mime.startswith("text/plain") and data:
        out.append(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace"))
    for part in payload.get("parts") or []:
        _text_parts(part, out)


def text_of(message: dict) -> str:
    out: list[str] = []
    _text_parts(message.get("payload") or {}, out)
    return "\n".join(out).strip()


def headers_of(message: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in (message.get("payload") or {}).get("headers") or []}


def mask_address(value: str) -> str:
    """Only the address, masked to its first character and domain; display names are dropped."""
    found = ADDRESS.findall(value or "")
    return ", ".join(f"{name[0]}***@{domain}" for name, domain in found) or "(no address)"


def as_turns(thread_id: str, messages: list[dict], me: str) -> list[dict]:
    """One turn per message, verbatim, with where and when. Outbound only when sent from the account itself."""
    turns = []
    for number, message in enumerate(messages, 1):
        headers = headers_of(message)
        sender = (headers.get("from") or "").lower()
        body = text_of(message) or "(没有纯文本正文,只有 HTML)"
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(message.get("internalDate") or 0) / 1000))
        turns.append({"src": f"gmail:{thread_id}", "line": number, "ts": stamp,
                      "role": "outbound" if me in sender else "inbound", "msg_id": message.get("id"),
                      "text": f"Subject: {headers.get('subject', '')}\nFrom: {mask_address(headers.get('from', ''))}\n\n{body}"})
    return turns


def cache_path(thread_id: str) -> Path:
    return CACHE_DIR / f"{thread_id}.json"


def load_thread(thread_id: str) -> list[dict]:
    path = cache_path(thread_id)
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("messages") or []
    except (OSError, ValueError):
        return []


def save_thread(thread_id: str, messages: list[dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = cache_path(thread_id).with_suffix(".tmp")
    tmp.write_text(json.dumps({"thread_id": thread_id, "messages": messages}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_path(thread_id))


def _registry() -> dict:
    return {"me": "", "threads": [], "seen": []}


def load_registry() -> dict:
    path = CACHE_DIR / "threads.json"
    data = _registry()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            data.update({k: loaded[k] for k in data if k in loaded})
        except (OSError, ValueError):
            pass
    return data


def save_registry(data: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / "threads.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def tracked_threads() -> list[str]:
    return list(load_registry()["threads"])


def track_threads(ids) -> list[str]:
    data = load_registry()
    for thread_id in ids:
        if thread_id and thread_id not in data["threads"]:
            data["threads"].append(thread_id)
    save_registry(data)
    return data["threads"]


def sync(days: int = 30, only=None, api=None) -> dict:
    """Bring the cache up to date. With `only` given, refresh those threads; otherwise list recent mail, track every
    thread that has mail from somebody else, and refresh all tracked threads. Returns counts."""
    api = api or default_api()
    registry = load_registry()
    me = registry["me"] or str((api.profile() or {}).get("emailAddress", "")).lower()
    registry["me"] = me
    stats = {"threads": 0, "new_messages": 0, "discovered": 0, "failed": 0, "unchanged": 0}
    wanted = list(only) if only else list(registry["threads"])
    seen = list(registry.get("seen") or [])
    pending: dict[str, list] = {}
    if not only:
        listed = api.get("/messages", {"q": f"newer_than:{max(1, days)}d", "maxResults": 500}).get("messages") or []
        for item in listed:
            pending.setdefault(item.get("threadId"), []).append(item["id"])
        fresh_ids = [item["id"] for item in listed if item["id"] not in set(seen)][:MAX_NEW_IDS_PER_RUN]
        for item in listed:
            if item["id"] not in fresh_ids:
                continue                                   # already looked at (or left for the next run): no metadata call
            message = api.get(f"/messages/{item['id']}", {"format": "metadata", "metadataHeaders": "From"})
            seen.append(item["id"])
            sender = (headers_of(message).get("from") or "").lower()
            thread_id = message.get("threadId") or item.get("threadId")
            if thread_id and me not in sender and thread_id not in wanted:
                wanted.append(thread_id)
                stats["discovered"] += 1
        stats["listed"] = len(listed)
        stats["new_ids"] = len(fresh_ids)
    registry["seen"] = seen[-3000:]
    for thread_id in wanted:
        if thread_id in registry["threads"] and all(mid in {m.get("id") for m in load_thread(thread_id)}
                                                   for mid in pending.get(thread_id, [])):
            stats["unchanged"] += 1                    # nothing new listed for it: no full fetch
            continue
        try:
            fetched = (api.get(f"/threads/{thread_id}", {"format": "full"}) or {}).get("messages") or []
        except MailError:
            stats["failed"] += 1
            continue
        cached = load_thread(thread_id)
        known = {m.get("id") for m in cached}
        fresh = [m for m in fetched if m.get("id") not in known]
        if fresh or not cached:
            save_thread(thread_id, cached + fresh if cached else fetched)
        stats["new_messages"] += len(fresh)
    registry["threads"] = sorted(set(registry["threads"]) | set(wanted))
    stats["threads"] = len(registry["threads"])
    save_registry(registry)
    return stats


def all_turns(api=None) -> list[dict]:
    """Every cached message as a turn. Reads the cache only; `api` is accepted and ignored so callers can pass theirs."""
    registry = load_registry()
    turns: list[dict] = []
    for thread_id in registry["threads"]:
        turns.extend(as_turns(thread_id, load_thread(thread_id), registry["me"]))
    return sorted(turns, key=lambda turn: (turn["ts"], turn["src"], turn["line"]))


def _recall():
    spec = importlib.util.spec_from_file_location("compass_verbatim_recall", Path(__file__).resolve().parent / "verbatim_recall.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The original text of email threads, kept verbatim for recall.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("sync", help="refresh tracked threads and discover new partner threads")
    run.add_argument("--days", type=int, default=30)
    run.add_argument("--threads", nargs="*", default=None)
    find = commands.add_parser("search", help="search the cache (no network)")
    find.add_argument("query")
    find.add_argument("--top", type=int, default=5)
    find.add_argument("--min-coverage", type=float, default=0.0)
    find.add_argument("--days", type=int, default=0)
    show = commands.add_parser("show", help="print a thread's original messages from the cache")
    show.add_argument("thread")
    show.add_argument("--last", type=int, default=5)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.command == "sync":
        try:
            stats = sync(days=args.days, only=args.threads)
        except MailError as error:
            print(str(error), file=sys.stderr)
            return 2
        print("mail sync: " + ", ".join(f"{k} {v}" for k, v in stats.items()) + f" · tracked: {', '.join(tracked_threads())}")
        return 0
    turns = all_turns()
    if args.command == "show":
        mine = [t for t in turns if t["src"] == f"gmail:{args.thread}"][-args.last:]
        for turn in mine:
            print(f"[{turn['ts']}] {turn['role']} · {turn['src']}:{turn['line']} · {turn['msg_id']}")
            print(turn["text"])
            print()
        return 0 if mine else 1
    hits = _recall().search(turns, args.query, top=args.top, min_coverage=args.min_coverage, days=args.days)
    print(f"mail verbatim · {len(turns)} messages from {len(tracked_threads())} threads · hits: {len(hits)}")
    for hit in hits:
        print(f"[{hit['ts']}] {hit['role']} · {hit['src']}:{hit['line']} · score {hit['score']:.2f} · coverage {hit.get('coverage', 1):.2f}")
        print(hit["text"][:800])
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
