#!/usr/bin/env python3
"""R29: daily external follow-up inventory from the verbatim Gmail/GitHub caches.

`report --sync` performs read-only Gmail/GitHub API calls, then writes sender/time/subject details to
runtime/audit/followups/ (gitignored: mail subjects do not belong in the public repository). The audit
row receives counts only. `resolve` records a local, reasoned "no reply needed" disposition; it never
marks mail read, comments on GitHub, or sends anything. A newer message/comment is a new pending item.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def sibling(name: str):
    """python -I does not put the script directory on sys.path; load the existing verbatim tools by path."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


vg = sibling("verbatim_github")
vm = sibling("verbatim_mail")

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "runtime" / "audit" / "followups"
STATE = Path.home() / ".claude" / ".cache" / "compass" / "followups" / "resolved.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_ts(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def mail_ts(message: dict) -> str:
    return datetime.fromtimestamp(int(message.get("internalDate") or 0) / 1000, timezone.utc).isoformat().replace(
        "+00:00", "Z")


def collect_gmail(registry: dict, load_thread, resolved: dict) -> list[dict]:
    """All unread external INBOX mail; only newer unread in an established thread is pending reply."""
    me = (registry.get("me") or "").lower()
    if not me:
        raise ValueError("Gmail profile has no own address; refusing to misclassify every message")
    rows = []
    for thread_id in registry.get("threads") or []:
        messages = load_thread(thread_id) or []
        outbound = [int(m.get("internalDate") or 0) for m in messages
                    if me in (vm.headers_of(m).get("from") or "").lower()]
        last_out = max(outbound or [0])
        for message in messages:
            headers = vm.headers_of(message)
            labels = message.get("labelIds") or []
            sender = headers.get("from") or ""
            if "UNREAD" not in labels or "INBOX" not in labels or me in sender.lower():
                continue
            stamp = int(message.get("internalDate") or 0)
            key = "gmail:" + str(message.get("id"))
            unanswered = bool(last_out and stamp > last_out)
            disposition = resolved.get(key) or {}
            rows.append({"kind": "gmail_unanswered" if unanswered else (
                "gmail_old_unread" if last_out else "gmail_new_unread"),
                "pending": unanswered and key not in resolved,
                "thread_id": thread_id, "message_id": str(message.get("id")), "ts": mail_ts(message),
                "sender": vm.mask_address(sender), "subject": headers.get("subject") or "(no subject)",
                "resolved_reason": disposition.get("reason") or ""})
    return sorted(rows, key=lambda row: (row["ts"], row["message_id"]))


def collect_github(cache: dict[str, dict], me: str, resolved: dict) -> list[dict]:
    """Open tracked issues whose latest external comment is newer than our latest comment."""
    if not me:
        raise ValueError("GitHub login is empty; refusing to misclassify our own comments")
    rows = []
    for ref, cached in cache.items():
        issue = cached.get("issue") or {}
        if issue.get("state") != "open":
            continue
        comments = cached.get("comments") or []
        own = [c.get("created_at") or "" for c in comments if (c.get("user") or {}).get("login", "").lower() == me.lower()]
        external = [c for c in comments if (c.get("user") or {}).get("login", "").lower() != me.lower()]
        if not external:
            continue
        latest = max(external, key=lambda c: c.get("created_at") or "")
        if (latest.get("created_at") or "") <= max(own or [""]):
            continue
        key = "github:" + str(latest.get("id"))
        if key in resolved:
            continue
        rows.append({"kind": "github_unanswered", "pending": True, "ref": ref, "message_id": str(latest.get("id")),
                     "ts": latest.get("created_at") or "", "author": (latest.get("user") or {}).get("login") or "?",
                     "subject": issue.get("title") or ref, "url": latest.get("html_url") or issue.get("html_url") or ""})
    return sorted(rows, key=lambda row: (row["ts"], row["ref"]))


def load_resolved(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)


def resolve(key: str, reason: str, path: Path = STATE, now: str | None = None) -> None:
    if not key.startswith(("gmail:", "github:")) or not reason.strip():
        raise ValueError("resolve needs gmail:/github: message key and a non-empty reason")
    state = load_resolved(path)
    atomic_json(path, dict(state, **{key: {"reason": reason.strip(), "ts": now or utc_now()}}))


def write_report(report: dict, out_dir: Path = OUT_DIR, now: str | None = None) -> Path:
    stamp = now or utc_now()
    document = dict(report, generated_at=stamp)
    atomic_json(out_dir / f"{stamp[:10]}.json", document)
    latest = out_dir / "latest.json"
    atomic_json(latest, document)
    return latest


def print_summary(report: dict, target: Path, now: str | None = None) -> int:
    gmail, github = report.get("gmail") or [], report.get("github") or []
    pending = [row for row in gmail + github if row.get("pending")]
    errors = report.get("sync_errors") or []
    oldest_h = -1
    if pending:
        current = parse_ts(now or utc_now())
        oldest_h = round((current - min(parse_ts(row["ts"]) for row in pending)) / 3600, 1)
    state = "ERROR" if errors else ("PENDING" if pending else "ok")
    print(f"RESULT {state} gmail={sum(bool(row.get('pending')) for row in gmail)} "
          f"github={sum(bool(row.get('pending')) for row in github)} unread={len(gmail)} "
          f"oldest_h={oldest_h} errors={len(errors)} details=runtime/audit/followups/{target.name}")
    return 2 if errors else (1 if pending else 0)


def discover_own_open_issues() -> list[str]:
    rows = vg._gh("repos/chunxiaoxx/nautilus-compass/issues?state=open&per_page=100")
    return [f"chunxiaoxx/nautilus-compass#{row['number']}" for row in rows if row.get("number")]


def run_report(sync: bool, out_dir: Path = OUT_DIR) -> int:
    errors = []
    if sync:
        try:
            vm.sync(days=30)
        except (vm.MailError, OSError, ValueError) as exc:
            errors.append(f"gmail sync: {type(exc).__name__}")
        try:
            vg.track(discover_own_open_issues())
            stats = vg.sync()
            if stats.get("failed"):
                errors.append(f"github sync failed={stats['failed']}")
        except (vg.GitHubError, OSError, ValueError) as exc:
            errors.append(f"github sync: {type(exc).__name__}")
    resolved = load_resolved()
    gmail = collect_gmail(vm.load_registry(), vm.load_thread, resolved)
    cache = {ref: vg.load_issue(ref) for ref in vg.tracked()}
    github = collect_github(cache, vg._whoami(vg._gh), resolved)
    target = write_report({"gmail": gmail, "github": github, "sync_errors": errors}, out_dir=out_dir)
    return print_summary({"gmail": gmail, "github": github, "sync_errors": errors}, target)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    report = commands.add_parser("report")
    report.add_argument("--sync", action="store_true", help="refresh sources read-only before reporting")
    resolve_parser = commands.add_parser("resolve")
    resolve_parser.add_argument("key")
    resolve_parser.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    if args.command == "resolve":
        resolve(args.key, args.reason)
        print(f"resolved {args.key} (local audit disposition only)")
        return 0
    return run_report(args.sync)


if __name__ == "__main__":
    raise SystemExit(main())
