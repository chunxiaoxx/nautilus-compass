"""ops/verbatim_recall.py — recall over the original text of past sessions (the transcript jsonl files).

What must hold: only what was actually said is indexed — human prompts and the assistant's own words, taken
verbatim from the transcript, never a summary or a distilled card; every hit carries its coordinates (which file,
which line, when) so it can be opened and checked; tool output, tool calls, thinking, hook injections, API error
messages and subagent side-chains are left out; the index is incremental and notices a file that was rewritten.
"""
import importlib.util
import json
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("verbatim_recall", REPO / "ops" / "verbatim_recall.py")
vr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vr)


def user_line(text, ts="2026-11-20T10:00:00.000Z", **extra):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}, **extra}


def assistant_line(text, ts="2026-11-20T10:00:05.000Z", **extra):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}, **extra}


def write_session(tmp_path, name, records):
    path = tmp_path / "proj" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


SESSION_A = [
    user_line("qixuw 渠道 10/24 起换成 Code80,以后 opus 走 code80", ts="2026-10-24T12:00:00.000Z"),
    {"type": "user", "timestamp": "2026-10-24T12:00:10.000Z", "message": {"role": "user", "content": [
        {"type": "text", "text": "顺便查一下并发的读数"},
        {"type": "tool_result", "content": "TOOL OUTPUT 词典测试 qwertyuiop 9999"}]}},
    {"type": "assistant", "timestamp": "2026-10-24T12:00:20.000Z", "message": {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "THINKING 不该进索引 zzzzzz"},
        {"type": "tool_use", "name": "Bash", "input": {"command": "echo TOOL CALL yyyyyy"}},
        {"type": "text", "text": "实测:Code80 的 opus 上游拒绝并发。"}]}},
    assistant_line("API Error: 503 No available channel (request id: abc)", ts="2026-10-24T12:00:30.000Z", isApiErrorMessage=True),
    user_line("<system-reminder>hook 注入 a1b2c3d4</system-reminder>\n继续推进", ts="2026-10-24T12:01:00.000Z"),
    user_line("meta 行不该进索引 e5f6g7h8", ts="2026-10-24T12:01:10.000Z", isMeta=True),
    user_line("旁支子代理的话不该进 i9j0k1l2", ts="2026-10-24T12:01:20.000Z", isSidechain=True),
    {"type": "user", "timestamp": "2026-10-24T12:01:30.000Z", "isCompactSummary": True, "message": {"role": "user", "content": "压缩摘要 m3n4o5p6"}},
    {"type": "attachment", "timestamp": "2026-10-24T12:01:40.000Z", "message": None},
    user_line("很久以前的一句 qixuw 旧话", ts="2026-06-01T09:00:00.000Z"),
]


def test_only_what_was_said_is_indexed_with_coordinates(tmp_path):
    path = write_session(tmp_path, "a.jsonl", SESSION_A)
    turns, offset = vr.extract_turns(path)
    assert [t["text"] for t in turns] == [
        "qixuw 渠道 10/24 起换成 Code80,以后 opus 走 code80",
        "顺便查一下并发的读数",
        "实测:Code80 的 opus 上游拒绝并发。",
        "继续推进",
        "很久以前的一句 qixuw 旧话"]
    assert turns[0]["src"] == "a.jsonl" and turns[0]["line"] == 1 and turns[0]["role"] == "user"
    assert turns[0]["ts"] == "2026-10-24T12:00:00.000Z"
    assert turns[2]["role"] == "assistant" and turns[2]["line"] == 3 and turns[3]["line"] == 5
    assert offset == path.stat().st_size


def test_search_finds_the_original_words_and_ranks_by_coverage(tmp_path):
    path = write_session(tmp_path, "a.jsonl", SESSION_A)
    turns, _ = vr.extract_turns(path)
    hits = vr.search(turns, "Code80 并发", days=3650)
    assert hits[0]["text"] == "实测:Code80 的 opus 上游拒绝并发。"
    assert {h["text"] for h in hits[:2]} == {"实测:Code80 的 opus 上游拒绝并发。", "顺便查一下并发的读数"}
    for hit in hits:
        assert hit["src"] == "a.jsonl" and isinstance(hit["line"], int) and hit["score"] > 0
    assert hits[0]["coverage"] == 1.0                                   # it says both Code80 and 并发
    # a long prompt that shares one common word with a turn is not a hit for automatic injection
    assert vr.search(turns, "compass 长期记忆应该真正发挥出作用 推进", days=3650, min_coverage=0.6) == []
    assert len(vr.search(turns, "Code80 并发", days=3650, min_coverage=0.6)) == 2


def test_search_filters_by_role_date_and_substring(tmp_path):
    path = write_session(tmp_path, "a.jsonl", SESSION_A)
    turns, _ = vr.extract_turns(path)
    now = time.mktime(time.strptime("2026-12-06", "%Y-%m-%d"))
    assert {h["text"] for h in vr.search(turns, "qixuw", days=3650, role="user", now=now)} == {
        "qixuw 渠道 10/24 起换成 Code80,以后 opus 走 code80", "很久以前的一句 qixuw 旧话"}
    assert vr.search(turns, "qixuw", days=3650, role="assistant", now=now) == []     # qixuw was only mentioned by the human
    assert vr.search(turns, "qixuw", days=120, now=now) and all(
        h["text"] != "很久以前的一句 qixuw 旧话" for h in vr.search(turns, "qixuw", days=120, now=now))
    assert [h["text"] for h in vr.search(turns, "qixuw", days=3650, contains="旧话", now=now)] == ["很久以前的一句 qixuw 旧话"]
    assert vr.search(turns, "qwertyuiop", days=3650, now=now) == []          # tool output was never indexed


def test_index_is_incremental_and_rebuilds_a_rewritten_file(tmp_path, monkeypatch):
    monkeypatch.setattr(vr, "CACHE_DIR", tmp_path / "cache")
    write_session(tmp_path, "a.jsonl", SESSION_A)
    write_session(tmp_path, "b.jsonl", [user_line("另一个会话:R26 公网入口加了主备", ts="2026-12-05T20:00:00.000Z")])
    turns, stats = vr.build_index("proj", root=tmp_path)
    assert stats["files"] == 2 and len(turns) == 6 and stats["reused"] == 0
    assert vr.build_index("proj", root=tmp_path)[1]["reused"] == 2      # nothing changed: every file reused
    with (tmp_path / "proj" / "a.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(user_line("追加的一句:参考摘要已入仓", ts="2026-12-06T09:00:00.000Z"), ensure_ascii=False) + "\n")
    turns, stats = vr.build_index("proj", root=tmp_path)
    assert len(turns) == 7 and turns[-1]["text"] == "追加的一句:参考摘要已入仓" and stats["reused"] == 1 and stats["extended"] == 1
    write_session(tmp_path, "a.jsonl", [user_line("重写后的会话 r7s8t9u0", ts="2026-12-06T10:00:00.000Z")])   # smaller than recorded
    turns, stats = vr.build_index("proj", root=tmp_path)
    assert stats["rebuilt"] == 1 and [t["text"] for t in turns if t["src"] == "a.jsonl"] == ["重写后的会话 r7s8t9u0"]
    assert vr.build_index("proj", root=tmp_path)[1]["reused"] == 2      # the rewritten file is not parsed again afterwards


def test_a_partial_last_line_is_left_for_the_next_run(tmp_path):
    path = write_session(tmp_path, "a.jsonl", SESSION_A[:1])
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"type":"user","timestamp":"2026-12-06T11:00:00.000Z","message":{"role":"user","con')
    turns, offset = vr.extract_turns(path)
    assert len(turns) == 1 and offset < path.stat().st_size


def test_output_carries_the_way_back_to_the_source(tmp_path):
    path = write_session(tmp_path, "a.jsonl", SESSION_A)
    turns, _ = vr.extract_turns(path)
    hits = vr.search(turns, "Code80 并发", days=3650)
    out = vr.format_hits(hits, project="proj", width=40)
    assert "proj/a.jsonl:3" in out and "2026-10-24T12:00:20" in out and "assistant" in out
    assert "实测:Code80 的 opus 上游拒绝并发。" in out


def test_tokenizer_keeps_identifiers_and_handles_chinese():
    tokens = vr.tokenize("Code80 a2a-x402#198 R26 渠道 更换")
    assert {"code80", "a2a", "x402", "198", "r26", "渠", "道", "渠道", "更", "换", "更换"} <= set(tokens)


def test_a_worktree_of_a_repository_belongs_to_the_repositorys_own_project(tmp_path):
    repo = tmp_path / "proj"
    plain = vr.project_name_for(repo)
    assert vr.project_name_for(repo / ".claude" / "worktrees" / "some-name") == plain
    assert vr.project_name_for(repo / ".claude" / "worktrees" / "some-name" / "ops") == plain
    elsewhere = tmp_path / "worktrees" / "x"                 # a folder merely called "worktrees" is a project of its own
    assert vr.project_name_for(elsewhere) == vr.project_name_for(tmp_path / "worktrees" / "x") != plain


def test_cli_can_search_the_mail_cache_too(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("verbatim_mail_for_cli", REPO / "ops" / "verbatim_mail.py")
    mail = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mail)
    (tmp_path / "mail").mkdir()
    (tmp_path / "mail" / "t9.json").write_text(json.dumps({"thread_id": "t9", "messages": [
        {"id": "m1", "internalDate": "1796022240000", "payload": {"headers": [{"name": "From", "value": "Partner <p@example.org>"},
                                                                              {"name": "Subject", "value": "横评"}],
                                                                "parts": [{"mimeType": "text/plain", "body": {"data": "5L-u5pS556i_"}}]}},
    ]}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "mail" / "threads.json").write_text(json.dumps({"me": "me@example.com", "threads": ["t9"]}), encoding="utf-8")
    monkeypatch.setattr(mail, "CACHE_DIR", tmp_path / "mail")
    monkeypatch.setattr(vr, "_EXTRA", {"mail": mail})
    assert vr.main(["横评 修改稿", "--project", "proj", "--source", "mail"]) == 0
    out = capsys.readouterr().out
    assert "mail: 1 messages from 1 threads" in out and "gmail:t9:1" in out and "inbound" in out
    assert vr.main(["不存在的词 zzz", "--project", "proj", "--source", "mail"]) == 1
