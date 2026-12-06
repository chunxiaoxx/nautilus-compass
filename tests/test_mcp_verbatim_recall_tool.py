"""The `verbatim_recall` tool of the MCP server: recall over the original text of past sessions.

What must hold: the tool returns what was actually said, verbatim, with the place it came from; it is a read-only
tool (the token scope map gates it under tools.read like recall); it needs a query; when nothing matches it says
so instead of failing.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def server(tmp_path, monkeypatch):
    verbatim = _load("verbatim_recall_under_test", ROOT / "ops" / "verbatim_recall.py")
    monkeypatch.setattr(verbatim, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(verbatim, "DEFAULT_ROOT", tmp_path / "root")
    project = tmp_path / "root" / "proj"
    project.mkdir(parents=True)
    rows = [
        {"type": "user", "timestamp": "2026-10-24T12:00:00.000Z", "message": {"role": "user", "content": "qixuw 渠道 10/24 起换成 Code80"}},
        {"type": "assistant", "timestamp": "2026-10-24T12:00:20.000Z", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "echo TOOL CALL zzz"}},
            {"type": "text", "text": "实测:Code80 的 opus 上游拒绝并发。"}]}},
    ]
    with (project / "a.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    srv = _load("mcp_server_under_test", ROOT / "mcp_server.py")
    monkeypatch.setattr(srv, "_VERBATIM_MODULE", verbatim)
    return srv


def test_tool_returns_the_original_words_with_their_coordinates(server):
    result = server.tool_verbatim_recall({"query": "Code80 并发", "project": "proj"})
    assert not result.get("isError")
    text = result["content"][0]["text"]
    assert "实测:Code80 的 opus 上游拒绝并发。" in text
    assert "proj/a.jsonl:2" in text and "2026-10-24T12:00:20" in text
    assert "turns from 1 transcripts" in text and "TOOL CALL" not in text


def test_tool_says_so_when_nothing_matches(server):
    result = server.tool_verbatim_recall({"query": "zzz-not-there", "project": "proj"})
    assert not result.get("isError") and "no turn mentions" in result["content"][0]["text"]


def test_tool_needs_a_query(server):
    result = server.tool_verbatim_recall({"project": "proj"})
    assert result.get("isError") and "needs a query" in result["content"][0]["text"]


def test_tool_searches_mail_threads_too(server, tmp_path, monkeypatch):
    mail = _load("verbatim_mail_under_test", ROOT / "ops" / "verbatim_mail.py")
    monkeypatch.setattr(mail, "CACHE_DIR", tmp_path / "mail")
    save = tmp_path / "mail" / "t9.json"
    save.parent.mkdir(parents=True)
    save.write_text(json.dumps({"thread_id": "t9", "messages": [
        {"id": "m1", "internalDate": "1796022240000", "payload": {"headers": [{"name": "From", "value": "Partner <p@example.org>"},
                                                                              {"name": "Subject", "value": "横评"}],
                                                                "parts": [{"mimeType": "text/plain", "body": {"data": "5L-u5pS556i_"}}]}},
    ]}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "mail" / "threads.json").write_text(json.dumps({"me": "me@example.com", "threads": ["t9"]}), encoding="utf-8")
    server._SOURCE_MODULES["mail"] = mail
    result = server.tool_verbatim_recall({"query": "横评 修改稿", "project": "proj", "source": "mail"})
    text = result["content"][0]["text"]
    assert not result.get("isError") and "gmail:t9:1" in text and "修改稿" in text and "mail: 1 messages from 1 threads" in text
    assert server.TOOLS["verbatim_recall"]["schema"]["inputSchema"]["properties"]["source"]["enum"] == ["sessions", "mail", "github", "platform", "repo", "all"]


def test_tool_searches_github_and_platform_caches_too(server):
    from types import SimpleNamespace
    github = SimpleNamespace(all_turns=lambda: [{"src": "github:a/b#1", "line": 2, "ts": "2026-12-01T14:06:40Z", "role": "inbound",
                                                "text": "Please post the digests ahead of Dec 7."}], tracked=lambda: ["a/b#1"])
    platform = SimpleNamespace(all_turns=lambda: [{"src": "platform:9", "line": 1, "ts": "2026-12-01T11:53:50Z", "role": "inbound",
                                                  "text": "请签一枚只读令牌,并吊销泄漏的那枚。"}])
    empty_mail = SimpleNamespace(all_turns=lambda: [], tracked_threads=lambda: [])
    repo = SimpleNamespace(all_turns=lambda: [{"src": "repo:docs/ops.md", "line": 7, "ts": "2026-12-05T10:00:00Z", "role": "doc",
                                              "text": "Code80 的 opus 上游拒绝并发,只能串行。"}],
                           roots_label=lambda: r"C:\proj")
    server._SOURCE_MODULES["github"], server._SOURCE_MODULES["platform"], server._SOURCE_MODULES["repo"] = github, platform, repo
    server._SOURCE_MODULES["mail"] = empty_mail                 # never touch this machine's real mail cache from a test
    result = server.tool_verbatim_recall({"query": "digests Dec 7", "project": "proj", "source": "github"})
    assert "github:a/b#1:2" in result["content"][0]["text"] and "github: 1 entries from 1 issues" in result["content"][0]["text"]
    result = server.tool_verbatim_recall({"query": "只读令牌 吊销", "project": "proj", "source": "all", "top": 3})
    text = result["content"][0]["text"]
    assert "platform:9" in text and "platform: 1 letters" in text and "mail: 0 messages" in text
    assert "repo: 1 chunks of documents in C:\\proj" in text          # the summary says which checkout was read
    result = server.tool_verbatim_recall({"query": "opus 上游拒绝并发", "project": "proj", "source": "repo", "top": 1})
    assert "repo:docs/ops.md:7" in result["content"][0]["text"]
    assert server.tool_verbatim_recall({"query": "x", "project": "proj", "source": "phone"})["isError"]


def test_tool_is_registered_as_read_only(server):
    assert server.TOOLS["verbatim_recall"]["fn"] is server.tool_verbatim_recall
    assert server.TOOL_SCOPE_MAP["verbatim_recall"] == "tools.read"
    assert server.TOOLS["verbatim_recall"]["schema"]["inputSchema"]["required"] == ["query"]
