"""ops/verbatim_github.py — the original text of GitHub issue threads, kept verbatim for recall.

What must hold: the issue body and every comment are stored as written, with author and time; our own comments
are outbound, everybody else's inbound; refreshing brings back only comments that were not there before; the
cache is read and searched without touching the network; the tracked-issue list is explicit and seeded once.
"""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vg = _load("verbatim_github_under_test", REPO / "ops" / "verbatim_github.py")
vr = _load("verbatim_recall_for_github_test", REPO / "ops" / "verbatim_recall.py")

ISSUE = {"number": 198, "title": "Invitation: connect your A2A users", "body": "We run a settlement network.",
         "user": {"login": "alanwang100"}, "created_at": "2026-11-20T10:00:00Z", "pull_request": None}
C1 = {"id": 11, "body": "We will verify your ledger read-only.", "user": {"login": "chunxiaoxx"}, "created_at": "2026-11-30T16:00:00Z"}
C2 = {"id": 12, "body": "Confirmed. Please post the digests ahead of Dec 7.", "user": {"login": "alanwang100"}, "created_at": "2026-12-01T14:06:40Z"}
C3 = {"id": 13, "body": "Here are the exact digests.", "user": {"login": "alanwang100"}, "created_at": "2026-12-01T14:10:00Z"}


class FakeGitHub:
    def __init__(self, issue, comments):
        self.issue, self.comments, self.calls = issue, list(comments), []

    def __call__(self, path):
        self.calls.append(path)
        if "/comments" in path:
            return list(self.comments)
        return dict(self.issue)


def test_turns_keep_author_role_and_coordinates(tmp_path, monkeypatch):
    monkeypatch.setattr(vg, "CACHE_DIR", tmp_path / "gh")
    turns = vg.as_turns("google-agentic-commerce/a2a-x402#198", ISSUE, [C1, C2], "chunxiaoxx")
    assert [t["role"] for t in turns] == ["inbound", "outbound", "inbound"]
    assert [t["line"] for t in turns] == [0, 1, 2] and turns[0]["src"] == "github:google-agentic-commerce/a2a-x402#198"
    assert "Invitation: connect your A2A users" in turns[0]["text"] and "We run a settlement network." in turns[0]["text"]
    assert turns[2]["ts"] == "2026-12-01T14:06:40Z" and "alanwang100" in turns[2]["text"] and turns[2]["msg_id"] == "12"


def test_sync_is_incremental_and_reads_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(vg, "CACHE_DIR", tmp_path / "gh")
    monkeypatch.setattr(vg, "DEFAULT_TRACKED", ["google-agentic-commerce/a2a-x402#198"])
    gh = FakeGitHub(ISSUE, [C1, C2])
    stats = vg.sync(gh=gh)
    assert stats == {"threads": 1, "new_messages": 3, "failed": 0, "unchanged": 0}
    assert vg.tracked() == ["google-agentic-commerce/a2a-x402#198"]
    hits = vr.search(vg.all_turns(), "digests Dec 7", min_coverage=0.6)
    assert hits and "Please post the digests ahead of Dec 7." in hits[0]["text"]
    assert vg.sync(gh=gh)["unchanged"] == 1                    # nothing new: one listing call, no body call
    gh.comments.append(C3)
    stats = vg.sync(gh=gh)
    assert stats["new_messages"] == 1 and len(vg.all_turns()) == 4 and vg.all_turns()[-1]["role"] == "inbound"


def test_track_adds_issues_once(tmp_path, monkeypatch):
    monkeypatch.setattr(vg, "CACHE_DIR", tmp_path / "gh")
    monkeypatch.setattr(vg, "DEFAULT_TRACKED", [])
    vg.track(["a/b#1", "a/b#1"])
    assert vg.tracked() == ["a/b#1"]
    vg.track(["c/d#2"])
    assert vg.tracked() == ["a/b#1", "c/d#2"]
    assert vg.parse_ref("c/d#2") == ("c", "d", 2)


def test_bad_ref_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(vg, "CACHE_DIR", tmp_path / "gh")
    try:
        vg.parse_ref("no-issue-number")
    except vg.GitHubError as error:
        assert "owner/repo#number" in str(error)
    else:
        raise AssertionError("bad ref accepted")
