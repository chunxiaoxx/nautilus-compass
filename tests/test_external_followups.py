"""R29: daily external follow-up inventory from the same verbatim caches, with local-only details."""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ops"))

import external_followups as ef  # noqa: E402


def message(mid, ts, sender, subject="hello", unread=True):
    return {"id": mid, "threadId": "t", "internalDate": str(ts), "labelIds": ["INBOX"] + (["UNREAD"] if unread else []),
            "payload": {"headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}}


def registry():
    return {"me": "me@example.com", "threads": ["three-day-thread"]}


def test_three_days_without_a_dialog_keeps_every_unanswered_external_mail():
    threads = {"three-day-thread": [message("ours", 1000, "me@example.com"),
                                    message("day1", 2000, "partner@other.example", "day one"),
                                    message("day2", 3000, "partner@other.example", "day two"),
                                    message("day3", 4000, "partner@other.example", "day three")]}
    rows = ef.collect_gmail(registry(), threads.get, resolved={})
    assert [row["subject"] for row in rows] == ["day one", "day two", "day three"]
    assert all(row["pending"] for row in rows)
    assert rows[0]["sender"] == "p***@other.example"


def test_mail_already_answered_or_read_is_listed_only_if_still_unread_not_as_pending():
    threads = {"three-day-thread": [message("theirs", 1000, "partner@other.example", "old unread"),
                                    message("ours", 2000, "me@example.com"),
                                    message("read-new", 3000, "partner@other.example", "read", unread=False)]}
    rows = ef.collect_gmail(registry(), threads.get, resolved={})
    assert len(rows) == 1 and rows[0]["subject"] == "old unread" and not rows[0]["pending"]


def test_new_unread_sender_is_in_inventory_but_does_not_impersonate_an_existing_conversation():
    threads = {"three-day-thread": [message("new", 4000, "unknown@new.example", "possible opportunity")]}
    rows = ef.collect_gmail(registry(), threads.get, resolved={})
    assert len(rows) == 1 and rows[0]["kind"] == "gmail_new_unread" and not rows[0]["pending"]


def test_resolving_one_gmail_message_does_not_hide_other_unanswered_mail():
    threads = {"three-day-thread": [message("ours", 1000, "me@example.com"),
                                    message("a", 2000, "partner@other.example", "no reply needed"),
                                    message("b", 3000, "partner@other.example", "still needs reply")]}
    rows = ef.collect_gmail(registry(), threads.get, resolved={"gmail:a": {"reason": "notification only"}})
    assert [row["pending"] for row in rows] == [False, True]
    assert rows[0]["resolved_reason"] == "notification only"


def issue(state="open"):
    return {"title": "pilot", "state": state, "html_url": "https://example/issue"}


def comment(cid, author, ts):
    return {"id": cid, "created_at": ts, "user": {"login": author}, "html_url": f"https://example/comment/{cid}"}


def test_github_external_last_comment_is_pending_until_we_comment_or_the_issue_closes():
    cache = {"owner/repo#1": {"issue": issue(), "comments": [comment(1, "chunxiaoxx", "2026-12-01T00:00:00Z"),
                                                               comment(2, "maintainer", "2026-12-02T00:00:00Z")]},
             "owner/repo#2": {"issue": issue(), "comments": [comment(3, "maintainer", "2026-12-02T00:00:00Z"),
                                                               comment(4, "chunxiaoxx", "2026-12-03T00:00:00Z")]},
             "owner/repo#3": {"issue": issue("closed"), "comments": [comment(5, "maintainer", "2026-12-04T00:00:00Z")]}}
    rows = ef.collect_github(cache, me="chunxiaoxx", resolved={})
    assert len(rows) == 1 and rows[0]["ref"] == "owner/repo#1" and rows[0]["pending"]


def test_resolved_github_comment_is_quiet_but_a_new_external_comment_reopens_the_thread():
    cached = {"issue": issue(), "comments": [comment(10, "maintainer", "2026-12-02T00:00:00Z")]}
    assert ef.collect_github({"owner/repo#1": cached}, me="chunxiaoxx", resolved={"github:10": {}}) == []
    cached["comments"].append(comment(11, "maintainer", "2026-12-03T00:00:00Z"))
    rows = ef.collect_github({"owner/repo#1": cached}, me="chunxiaoxx", resolved={"github:10": {}})
    assert len(rows) == 1 and rows[0]["message_id"] == "11" and rows[0]["pending"]


def test_report_details_stay_in_the_ignored_local_directory_and_stdout_has_counts_only(tmp_path, capsys):
    report = {"gmail": [{"subject": "private subject", "pending": True, "ts": "2026-12-28T00:00:00Z"}],
              "github": [], "sync_errors": []}
    target = ef.write_report(report, out_dir=tmp_path, now="2026-12-28T15:00:00Z")
    assert target == tmp_path / "latest.json"
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["gmail"][0]["subject"] == "private subject" and (tmp_path / "2026-12-28.json").exists()
    rc = ef.print_summary(report, target, now="2026-12-28T15:00:00Z")
    out = capsys.readouterr().out
    assert rc == 1 and out.startswith("RESULT PENDING gmail=1 github=0 unread=1")
    assert "private subject" not in out and "runtime/audit/followups" in out


def test_the_audit_isolated_python_can_load_the_script_and_its_sibling_importers():
    done = subprocess.run([sys.executable, "-I", "-c", "import runpy; runpy.run_path('ops/external_followups.py')"],
                          cwd=REPO, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr


def test_resolve_writes_only_a_local_disposition_and_requires_a_reason(tmp_path):
    state = tmp_path / "resolved.json"
    ef.resolve("github:123", "maintainer said no action needed", path=state, now="2026-12-28T15:00:00Z")
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["github:123"]["reason"] == "maintainer said no action needed"
    try:
        ef.resolve("github:123", "", path=state)
    except ValueError:
        pass
    else:
        raise AssertionError("an empty reason would hide follow-ups without an audit trail")
