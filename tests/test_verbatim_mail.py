"""ops/verbatim_mail.py — the original text of email threads, kept verbatim so it can be recalled.

What must hold: what the other side wrote and what we wrote back is stored as received (plain text), never
summarised; a message counts as outbound only when it was sent from the account's own address; refreshing a thread
brings back only the messages that were not there before; discovery tracks threads that contain mail from
somebody else, not our own solo threads; the cache can be read and searched without touching the network;
full addresses never appear in what gets indexed (domain and first character only).
"""
import base64
import calendar
import importlib.util
import json
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vm = _load("verbatim_mail_under_test", REPO / "ops" / "verbatim_mail.py")
vr = _load("verbatim_recall_for_mail_test", REPO / "ops" / "verbatim_recall.py")

ME = "chunxiaoxx@gmail.com"


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode().rstrip("=")


def message(mid, thread, frm, text, ts_iso, subject="Re: 合作", html_only=False):
    parts = [{"mimeType": "text/html", "body": {"data": b64("<p>" + text + "</p>")}}]
    if not html_only:
        parts.insert(0, {"mimeType": "text/plain", "body": {"data": b64(text)}})
    millis = calendar.timegm(time.strptime(ts_iso, "%Y-%m-%dT%H:%M:%SZ")) * 1000
    return {"id": mid, "threadId": thread, "internalDate": str(millis),
            "payload": {"headers": [{"name": "From", "value": frm}, {"name": "Subject", "value": subject},
                                    {"name": "To", "value": "someone@example.com"}],
                        "parts": parts}}


class FakeAPI:
    """Stands in for the Gmail REST API. `threads` maps thread id -> list of messages; `inbox` is what list returns."""

    def __init__(self, threads, inbox):
        self.threads, self.inbox, self.calls = threads, inbox, []

    def profile(self):
        return {"emailAddress": ME}

    def get(self, path, params=None):
        self.calls.append(path)
        if path.endswith("/messages"):
            return {"messages": [{"id": m["id"], "threadId": m["threadId"]} for m in self.inbox], "resultSizeEstimate": len(self.inbox)}
        if "/messages/" in path:
            mid = path.rsplit("/", 1)[1]
            return next(m for m in self.inbox if m["id"] == mid)
        if "/threads/" in path:
            tid = path.rsplit("/", 1)[1]
            return {"id": tid, "messages": self.threads[tid]}
        raise AssertionError(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(vm, "CACHE_DIR", tmp_path / "mail")
    return tmp_path


T1 = [message("m1", "t1", "Partner <b@example.org>", "您好,横评的修改稿请核对。", "2026-11-30T04:49:00Z", subject="联合横评修改稿"),
      message("m2", "t1", f"Me <{ME}>", "数字核对完了,可以对上。", "2026-11-30T16:20:00Z", subject="联合横评修改稿")]
SOLO = [message("s1", "solo", f"Me <{ME}>", "自己给自己的备忘 qwertyuiop", "2026-12-01T02:00:00Z", subject="note")]


def test_text_of_keeps_plain_text_and_says_when_html_only():
    assert vm.text_of(T1[0]) == "您好,横评的修改稿请核对。"
    assert vm.text_of(message("h", "t", "x <x@example.org>", "正文", "2026-11-30T00:00:00Z", html_only=True)) == ""


def test_turns_carry_role_time_and_masked_address(env):
    turns = vm.as_turns("t1", T1, ME)
    assert [t["role"] for t in turns] == ["inbound", "outbound"]
    assert [t["line"] for t in turns] == [1, 2] and turns[0]["src"] == "gmail:t1"
    assert turns[0]["ts"].startswith("2026-11-30T04:49") and turns[0]["msg_id"] == "m1"
    assert "Subject: 联合横评修改稿" in turns[0]["text"] and "您好,横评的修改稿请核对。" in turns[0]["text"]
    assert ME not in json.dumps(turns, ensure_ascii=False) and "b***@example.org" in turns[0]["text"]   # domain and first character only
    assert turns[0]["text"].startswith("Subject:") and "<p>" not in turns[1]["text"]


def test_sync_discovers_partner_threads_refreshes_incrementally_and_reads_offline(env):
    api = FakeAPI({"t1": list(T1), "solo": list(SOLO)}, inbox=T1 + SOLO)
    stats = vm.sync(days=30, api=api)
    assert stats["threads"] == 1 and stats["new_messages"] == 2 and vm.tracked_threads() == ["t1"]     # our solo thread is not tracked
    turns = vm.all_turns()
    assert [t["text"].split(chr(10), 1)[1] for t in turns][0].startswith("From: b***@example.org")
    hits = vr.search(turns, "横评 修改稿 核对", min_coverage=0.6)
    assert hits and "您好,横评的修改稿请核对。" in hits[0]["text"] and hits[0]["src"] == "gmail:t1"
    # the other side answers (the new mail shows up in the listing and in the thread): one new message, one new turn
    answer = message("m3", "t1", "Partner <b@example.org>", "收到,先不发布,等您核对。", "2026-12-01T01:50:00Z")
    api.threads["t1"].append(answer)
    api.inbox.append(answer)
    stats = vm.sync(days=30, api=api)
    assert stats["new_messages"] == 1 and len(vm.all_turns()) == 3 and vm.all_turns()[-1]["role"] == "inbound"
    assert vm.sync(days=30, api=api)["new_messages"] == 0
    # a mail already looked at is not fetched again just to learn who sent it, and a thread with nothing new is not refetched
    calls_before = len(api.calls)
    stats = vm.sync(days=30, api=api)
    assert not [c for c in api.calls[calls_before:] if "/messages/" in c and "/messages/m3" not in c]
    assert not [c for c in api.calls[calls_before:] if "/threads/" in c] and stats["unchanged"] == 1


def test_all_turns_never_touches_the_network(env):
    class NoAPI:
        def get(self, *a, **k):
            raise AssertionError("network")

    monkey = vm.sync(days=30, api=FakeAPI({"t1": list(T1)}, inbox=T1))
    turns = vm.all_turns(api=NoAPI())
    assert len(turns) == 2
