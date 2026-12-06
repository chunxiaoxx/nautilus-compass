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
    monkeypatch.setattr(server, "_MAIL_MODULE", mail)
    result = server.tool_verbatim_recall({"query": "横评 修改稿", "project": "proj", "source": "mail"})
    text = result["content"][0]["text"]
    assert not result.get("isError") and "gmail:t9:1" in text and "修改稿" in text and "mail: 1 messages from 1 threads" in text
    assert server.TOOLS["verbatim_recall"]["schema"]["inputSchema"]["properties"]["source"]["enum"] == ["sessions", "mail", "all"]


def test_tool_is_registered_as_read_only(server):
    assert server.TOOLS["verbatim_recall"]["fn"] is server.tool_verbatim_recall
    assert server.TOOL_SCOPE_MAP["verbatim_recall"] == "tools.read"
    assert server.TOOLS["verbatim_recall"]["schema"]["inputSchema"]["required"] == ["query"]
