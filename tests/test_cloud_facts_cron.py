"""ops/cloud_facts_cron.py — 云机每天留一行事实(2026-12-24)。

背景:云机日志上限 500M,只够留约 17 小时。一个月里三次调查被它卡住(环境何时被清、坏 worker 几点起、嵌入服务
为何在 12/21 重启),每次都是事发时没人看、想查时已经没了。这个脚本由 crontab 每 6 小时跑一次,把四个服务的
启动时间与重启次数、网关的请求与错误计数、/compass/health 的读数、两块盘的用量写成一行 key=value,追加到数据盘。
服务重新启动过,就把该单元还留着的日志导出一份(疑似凭据的值打码)。
"""
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ops"))

import cloud_facts_cron as cfc  # noqa: E402


def load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "ops" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def facts(bge_since="2026-12-11T23:45:10", bge_state="active"):
    return {"compass_state": "active", "compass_since": "2026-12-11T23:45:02", "compass_restarts": 0,
            "compass-mcp-http_state": "active", "compass-mcp-http_since": "2026-12-08T14:01:00", "compass-mcp-http_restarts": 0,
            "compass-mcp-tcp_state": "active", "compass-mcp-tcp_since": "2026-12-11T23:46:00", "compass-mcp-tcp_restarts": 0,
            "compass-bge-daemon_state": bge_state, "compass-bge-daemon_since": bge_since, "compass-bge-daemon_restarts": 1,
            "gw_req": 1176, "gw_5xx": 0, "gw_first": "2026-12-23T17:07", "gw_last": "2026-12-24T13:50",
            "health_ok": True, "health_tier": "primary", "health_degraded": "-", "root_used_pct": 88, "data_used_pct": 47}


def test_the_facts_line_starts_with_the_time_and_keeps_a_stable_order():
    line = cfc.format_facts(dict(facts(), ts="2026-12-24T14:00:00+0800"))
    assert line.startswith("ts=2026-12-24T14:00:00+0800 compass_state=active compass_since=2026-12-11T23:45:02 compass_restarts=0 ")
    assert "gw_req=1176 gw_5xx=0" in line and "health_ok=True" in line and "root_used_pct=88" in line and line.endswith("data_used_pct=47")
    again = cfc.format_facts(dict(reversed(list(facts().items())), ts="2026-12-24T14:00:00+0800"))
    assert again == line                                              # the dict's order does not leak into the file


def test_a_restart_is_a_start_time_that_changed_since_the_previous_run():
    prev = {"since": {"compass-bge-daemon": "2026-12-11T23:45:10", "compass": "2026-12-11T23:45:02"}}
    assert cfc.detect_restarts({}, facts()) == []                     # first run: nothing to compare with
    assert cfc.detect_restarts(prev, facts()) == []
    moved = cfc.detect_restarts(prev, facts(bge_since="2026-12-21T09:11:52"))
    assert moved == [("compass-bge-daemon", "2026-12-21T09:11:52")]


def test_lines_that_look_like_credentials_are_masked_before_an_event_log_is_kept():
    masked = cfc.mask('Authorization: Bearer eyJhbGciOi.payload.sig accepted')
    assert "eyJhbGciOi.payload.sig" not in masked and masked == "Authorization: Bearer <masked> accepted"
    assert cfc.mask("token=abc123 secret: xyz api_key = k1 PASSWORD=hunter2") == "token=<masked> secret: <masked> api_key = <masked> PASSWORD=<masked>"
    assert cfc.mask('{"access_token":"abc.def","password": "hunter2"}') == '{"access_token":"<masked>","password": "<masked>"}'
    plain = "2026-12-21T09:10:58+0800 VM-0-8-ubuntu compass-bge-daemon[1]: [09:10:58] P9 cache · 1181 ops"
    assert cfc.mask(plain) == plain


def test_health_json_is_reduced_to_four_values():
    text = json.dumps({"ok": False, "tier": "degraded", "degraded_reasons": ["cloud_cpu_9886 unreachable"],
                       "components": {"local_gpu_9876": {"reachable": True}, "cloud_cpu_9886": {"reachable": False},
                                      "http_gateway": {"reachable": True}}})
    got = cfc.parse_health(text)
    assert (got["health_ok"], got["health_tier"], got["health_degraded"]) == (False, "degraded", "cloud_cpu_9886 unreachable")
    assert got["health_unreachable"] == "cloud_cpu_9886"
    assert cfc.parse_health("not json") == {"health_ok": None, "health_tier": "?", "health_degraded": "unreadable", "health_unreachable": "?"}


def test_each_run_appends_one_line_and_keeps_the_log_of_a_restart(tmp_path):
    out = tmp_path / "facts"
    kept = []

    def fake_event(unit, since, out_dir):
        target = Path(out_dir) / "events" / cfc.event_name(unit, since)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("masked journal\n", encoding="utf-8")
        kept.append(target.name)

    assert cfc.event_name("u", "2026-12-21T09:11:52") == "u--2026-12-21T091152.log"   # no colon: invalid on Windows
    clock = iter(["2026-12-24T08:00:00+0800", "2026-12-24T14:00:00+0800"])
    assert cfc.run(out, facts, now=lambda: next(clock), event_fn=fake_event, journal_fn=lambda unit, out_dir: 0,
                   file_fn=lambda out_dir: 0) == 0
    lines = (out / "facts.tsv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("# ") and lines[1].startswith("ts=2026-12-24T08:00:00+0800 ") and len(lines) == 2
    assert kept == []

    rc = cfc.run(out, lambda: facts(bge_since="2026-12-21T09:11:52"), now=lambda: next(clock), event_fn=fake_event,
                 journal_fn=lambda unit, out_dir: 0, file_fn=lambda out_dir: 0)
    assert rc == 0
    lines = (out / "facts.tsv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and lines[-1].startswith("ts=2026-12-24T14:00:00+0800 ")
    assert kept == [cfc.event_name("compass-bge-daemon", "2026-12-21T09:11:52")]
    event_lines = (out / "events.log").read_text(encoding="utf-8").splitlines()
    assert event_lines[0].startswith("# ") and len(event_lines) == 2
    assert "unit=compass-bge-daemon" in event_lines[1] and "since=2026-12-21T09:11:52" in event_lines[1]


def test_a_service_that_is_not_active_still_gets_written_down_and_fails_the_run(tmp_path):
    assert cfc.run(tmp_path / "f", lambda: facts(bge_state="failed"), journal_fn=lambda unit, out_dir: 0,
                   file_fn=lambda out_dir: 0) == 1
    assert "compass-bge-daemon_state=failed" in (tmp_path / "f" / "facts.tsv").read_text(encoding="utf-8")


def test_a_restart_also_keeps_the_minutes_around_it_from_the_whole_machine(tmp_path, monkeypatch):
    """12/25: compass-mcp-tcp was SIGKILLed. Its own journal said only "killed, status=9"; who did it is in other units' lines."""
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return type("R", (), {"stdout": "x token=abc\n", "returncode": 0})()

    monkeypatch.setattr(cfc.subprocess, "run", fake_run)
    target = cfc.export_event("compass-mcp-tcp", "2026-12-25T10:21:38", tmp_path)
    context = target.with_name(target.name.replace(".log", ".context.log"))
    assert context.name == "compass-mcp-tcp--2026-12-25T102138.context.log" and context.exists()
    assert "token=<masked>" in context.read_text(encoding="utf-8") and "token=abc" not in context.read_text(encoding="utf-8")
    whole = [argv for argv in calls if argv[0] == "journalctl" and "-u" not in argv]
    assert len(whole) == 1 and whole[0][whole[0].index("--since") + 1] == "2026-12-25T10:05:38"
    assert whole[0][whole[0].index("--until") + 1] == "2026-12-25T10:22:38"


def test_the_journal_of_each_service_is_kept_on_the_data_disk_across_rotation(tmp_path):
    """R28: journald keeps about 17 hours. Each run appends what the journal has added since the last cursor, so
    /data/compass-facts/journal/<unit>.log keeps the whole history whatever journald has dropped."""
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        if "--after-cursor" in argv:
            return type("R", (), {"stdout": "line three token=zz\n-- cursor: s=2;i=3;b=1;m=9;t=x\n", "returncode": 0})()
        return type("R", (), {"stdout": "line one\n-- No entries --\nline two\n-- cursor: s=1;i=2;b=1;m=9;t=x\n", "returncode": 0})()

    assert cfc.append_journal("compass", tmp_path, run=fake_run) == 2            # first run: everything still retained
    assert cfc.append_journal("compass", tmp_path, run=fake_run) == 1            # then only what is new
    assert (tmp_path / "journal" / "compass.log").read_text(encoding="utf-8") == "line one\nline two\nline three token=<masked>\n"
    assert (tmp_path / "journal" / "compass.cursor").read_text(encoding="utf-8").strip() == "s=2;i=3;b=1;m=9;t=x"
    assert calls[0][calls[0].index("--since") + 1] == "-26h" and "--after-cursor" not in calls[0]
    assert calls[1][calls[1].index("--after-cursor") + 1] == "s=1;i=2;b=1;m=9;t=x" and calls[1][1:3] == ["-u", "compass"]


def test_a_run_with_nothing_new_leaves_the_cursor_alone(tmp_path):
    def fake_run(argv, **kw):
        return type("R", (), {"stdout": "-- No entries --\n", "returncode": 0})()
    cfc.append_journal("compass-bge-daemon", tmp_path, run=fake_run)
    assert not (tmp_path / "journal" / "compass-bge-daemon.cursor").exists()
    marker = tmp_path / "journal" / "compass-bge-daemon.log"
    assert "journald returned no entries; retention coverage starts here" in marker.read_text(encoding="utf-8")
    cfc.append_journal("compass-bge-daemon", tmp_path, run=fake_run)
    assert len(marker.read_text(encoding="utf-8").splitlines()) == 1       # no duplicate marker on later empty runs


def test_a_failed_journal_read_cannot_advance_the_cursor(tmp_path):
    def fake_run(argv, **kw):
        return type("R", (), {"stdout": "partial\n-- cursor: s=bad\n", "returncode": 1, "stderr": "failed"})()
    try:
        cfc.append_journal("compass", tmp_path, run=fake_run)
    except RuntimeError as exc:
        assert "journalctl" in str(exc)
    else:
        raise AssertionError("a failed journal read must fail the cron, not silently skip history")
    assert not (tmp_path / "journal" / "compass.cursor").exists()
    assert not (tmp_path / "journal" / "compass.log").exists()


def test_journalctl_exit_one_means_no_entries_not_a_failed_collection(tmp_path):
    def fake_run(argv, **kw):
        return type("R", (), {"stdout": "", "stderr": "-- No entries --\n", "returncode": 1})()
    assert cfc.append_journal("compass-mcp-http", tmp_path, run=fake_run) == 0
    assert not (tmp_path / "journal" / "compass-mcp-http.cursor").exists()


def test_every_run_keeps_the_journal_of_every_service(tmp_path):
    kept = []
    cfc.run(tmp_path / "f", facts, now=lambda: "2026-12-27T16:00:00+0800", journal_fn=lambda unit, out_dir: kept.append(unit),
            file_fn=lambda out_dir: kept.append("tcp-file"))
    assert kept == list(cfc.UNITS) + ["tcp-file"]


def test_the_timestamp_less_tcp_file_is_copied_from_a_byte_offset_with_collection_time(tmp_path):
    source = tmp_path / "mcp-tcp.log"
    source.write_bytes(b"old line without a timestamp\n")
    out = tmp_path / "facts"
    assert cfc.append_tcp_log(out, source=source, now=lambda: "2026-12-28T15:00:00+0800") == 0
    saved = out / "journal" / "compass-mcp-tcp.file.log"
    assert "old line without" not in saved.read_text(encoding="utf-8")   # do not date old lines as if they happened now
    assert "retention coverage starts here" in saved.read_text(encoding="utf-8")
    with source.open("ab") as handle:
        handle.write(b"new line token=abc\npartial")
    assert cfc.append_tcp_log(out, source=source, now=lambda: "2026-12-28T15:01:00+0800") == 1
    text = saved.read_text(encoding="utf-8")
    assert "2026-12-28T15:01:00+0800 new line token=<masked>" in text
    assert "partial" not in text                                   # keep the offset before an incomplete line
    with source.open("ab") as handle:
        handle.write(b" done\n")
    assert cfc.append_tcp_log(out, source=source, now=lambda: "2026-12-28T15:02:00+0800") == 1
    assert "2026-12-28T15:02:00+0800 partial done" in saved.read_text(encoding="utf-8")


def test_the_context_window_starts_well_before_the_new_start_because_systemd_waits_before_restarting():
    assert cfc.context_window("2026-12-25T10:21:38") == ("2026-12-25T10:05:38", "2026-12-25T10:22:38")


def test_systemctl_output_is_read_into_state_start_time_and_restart_count():
    text = "ActiveState=active\nActiveEnterTimestamp=Mon 2026-12-21 09:11:52 CST\nNRestarts=1\n"
    assert cfc.parse_unit(text) == {"state": "active", "since": "2026-12-21T09:11:52", "restarts": 1}
    assert cfc.parse_unit("ActiveState=inactive\nActiveEnterTimestamp=\nNRestarts=0\n") == {"state": "inactive", "since": "-", "restarts": 0}


def test_the_gateway_counts_come_from_the_gateway_journal_health_module():
    gjh = load("gateway_journal_health")
    assert gjh.summarize.__module__ == "gateway_journal_health"
    assert set(cfc.GATEWAY_KEYS) == {"req", "5xx", "login_ok", "login_rej", "login_err", "nomod", "tb", "first", "last"}
