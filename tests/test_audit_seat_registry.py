"""The audit seat's registry probe: every always-on thing is listed with how to prove it is alive, and the daily
check runs each proof. What must hold: a failed proof of a "red" row is RED, of an "amber"/"info" row AMBER; a
machine that cannot be reached is UNREACH, never a false green; one broken row never stops the others; a bad
moment on the network is retried once; the primitives are the only things that touch the machine, so the probe
itself is tested with them replaced.
"""
import importlib.util
import json
import socket
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("audit_seat_registry_under_test", REPO / "ops" / "audit_seat_round.py")
seat = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seat)


def registry(tmp_path, rows):
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return path


ROWS = [
    {"name": "看门狗", "alive": "上次运行 30 分钟内且结果 0", "level": "red", "check": {"type": "windows_task", "task": "wd", "max_age_min": 30}},
    {"name": "入口", "alive": "回 401", "level": "red", "check": {"type": "http", "method": "POST", "url": "https://x/mcp/", "expect": 401, "timeout_s": 5}},
    {"name": "云端服务", "alive": "active", "level": "red", "check": {"type": "ssh_cloud", "command": "systemctl is-active x", "expect": "active"}},
    {"name": "守护进程", "alive": "预热成功", "level": "red", "check": {"type": "local_cmd", "argv": ["python", "-I", "ops/daemon_warmup.py"], "timeout_s": 5}},
    {"name": "插件同版", "alive": "sha 一致", "level": "amber", "check": {"type": "files_equal", "a": "p/daemon.py", "b": "daemon_v33.py"}},
    {"name": "Mac", "alive": "22 端口能建连", "level": "info", "check": {"type": "tcp", "host": "192.168.5.120", "port": 22, "timeout_s": 1}},
]


def patch_all(monkeypatch, **over):
    good = {"_task_state": lambda task: (5, 0), "_http_status": lambda method, url, timeout_s: 401,
            "_run_cloud": lambda command, timeout=60: (0, "active\n"), "_run_local": lambda argv, timeout_s: (0, "ok"),
            "_sha": lambda path: "same", "_tcp": lambda host, port, timeout_s: True}
    good.update(over)
    for name, value in good.items():
        monkeypatch.setattr(seat, name, value)


def levels(rep):
    return {name.replace("登记表·", ""): (lv, reading) for name, lv, reading, _ in rep.rows}


def test_all_alive_is_green(tmp_path, monkeypatch):
    patch_all(monkeypatch)
    rep = seat.Report()
    seat.probe_registry(rep, registry(tmp_path, ROWS))
    assert all(lv == "GREEN" for lv, _ in levels(rep).values()) and len(rep.rows) == 6


def test_failures_get_the_level_of_their_row(tmp_path, monkeypatch):
    patch_all(monkeypatch,
              _task_state=lambda task: (90, 0),                      # too old → red
              _http_status=lambda method, url, timeout_s: None,      # no answer at all
              _run_cloud=lambda command, timeout=60: (0, "failed\n"),
              _run_local=lambda argv, timeout_s: (3, "timed out"),
              _sha=lambda path: str(path),                            # different → amber
              _tcp=lambda host, port, timeout_s: False)               # info row → amber, never red
    rep = seat.Report()
    seat.probe_registry(rep, registry(tmp_path, ROWS))
    got = levels(rep)
    assert got["看门狗"][0] == "RED" and "90" in got["看门狗"][1]
    assert got["入口"][0] == "RED" and got["云端服务"][0] == "RED" and got["守护进程"][0] == "RED"
    assert got["插件同版"][0] == "AMBER" and got["Mac"][0] == "AMBER" and "连不上" in got["Mac"][1]
    assert all(note for *_, note in rep.rows)                          # every row says what "alive" means


def test_unreachable_is_not_green_and_does_not_stop_the_rest(tmp_path, monkeypatch):
    def boom(command, timeout=60):
        raise OSError("ssh: connect timed out")
    patch_all(monkeypatch, _run_cloud=boom)
    rep = seat.Report()
    seat.probe_registry(rep, registry(tmp_path, ROWS))
    got = levels(rep)
    assert got["云端服务"][0] == "UNREACH" and "timed out" in got["云端服务"][1] and got["看门狗"][0] == "GREEN"
    assert rep.worst() == "UNREACH"


def test_a_task_that_is_running_right_now_counts_as_alive(tmp_path, monkeypatch):
    # 267009 (0x41301) is what Task Scheduler reports as the last result while the task is still running — which is
    # always the case for the audit seat's own row on 12/7 09:31: the scheduled run was red because of itself.
    patch_all(monkeypatch, _task_state=lambda task: (0, 267009))
    rep = seat.Report()
    seat.probe_registry(rep, registry(tmp_path, ROWS))
    assert levels(rep)["看门狗"][0] == "GREEN" and "正在运行" in levels(rep)["看门狗"][1]
    patch_all(monkeypatch, _task_state=lambda task: (0, 1))
    rep = seat.Report()
    seat.probe_registry(rep, registry(tmp_path, ROWS))
    assert levels(rep)["看门狗"][0] == "RED"                        # any other non-zero result is still a failure


def test_cloud_connection_is_tried_twice_before_it_counts_as_down(monkeypatch):
    calls = []

    def flaky(argv, **kw):
        calls.append(argv[-1])
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(argv, 60)
        return type("R", (), {"stdout": "active\n", "stderr": "", "returncode": 0})()
    monkeypatch.setattr(seat.subprocess, "run", flaky)
    assert seat._run_cloud("systemctl is-active x") == (0, "active\n") and len(calls) == 2
    monkeypatch.setattr(seat.subprocess, "run", lambda argv, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 60)))
    assert seat._run_cloud("systemctl is-active x") == (124, "")
    monkeypatch.setattr(seat.subprocess, "run", lambda argv, **kw: type("R", (), {"stdout": "", "stderr": "ssh: connect timed out", "returncode": 255})())
    assert seat._run_cloud("true") == (255, "")


def test_tcp_proof_needs_an_open_port_not_a_ping():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        assert seat._tcp("127.0.0.1", port, 3)
    finally:
        srv.close()
    assert not seat._tcp("127.0.0.1", port, 2)


def test_shipped_registry_names_how_each_row_stays_alive():
    rows = json.loads((REPO / "ops" / "service_registry.json").read_text(encoding="utf-8"))
    names = [row["name"] for row in rows]
    assert len(names) == len(set(names)) and len(rows) >= 10
    assert all(row["alive"] and row["owner"] and row["level"] in ("red", "amber", "info") and "type" in row["check"] for row in rows)
    assert {"本机记忆守护进程", "公网召回入口", "云端嵌入服务", "A2A 每日核验定时任务"} <= set(names)
    kinds = {row["check"]["type"] for row in rows}
    assert kinds <= {"windows_task", "http", "ssh_cloud", "local_cmd", "files_equal", "tcp"}   # every kind has a proof above


def test_cloud_commands_go_straight_to_the_cloud_not_through_the_mac(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return type("R", (), {"stdout": "", "stderr": "", "returncode": 0})()
    monkeypatch.setattr(seat.subprocess, "run", fake_run)
    seat.cloud("echo hi")
    assert "cloud" in seen["argv"] and seat.MAC not in seen["argv"]


def test_mailbox_count_falls_back_to_this_machine_when_the_mac_is_down(monkeypatch):
    monkeypatch.setattr(seat, "mac", lambda script, timeout=90: "\n[err]ssh: connect to host 192.168.5.120 port 22: Connection timed out")
    monkeypatch.setattr(seat.subprocess, "run", lambda argv, **kw: type("R", (), {"stdout": "--- id 1 a→compass\nbody\ntotal: 3\n", "stderr": "", "returncode": 0})())
    rep = seat.Report()
    seat.probe_mailbox(rep)
    assert rep.rows[-1][:3] == ("平台信箱未读", "AMBER", "unread=3(经本机)")

    monkeypatch.setattr(seat, "mac", lambda script, timeout=90: "total: 0")
    rep = seat.Report()
    seat.probe_mailbox(rep)
    assert rep.rows[-1][:3] == ("平台信箱未读", "GREEN", "unread=0(经Mac)")

    monkeypatch.setattr(seat, "mac", lambda script, timeout=90: "[err]timed out")
    monkeypatch.setattr(seat.subprocess, "run", lambda argv, **kw: type("R", (), {"stdout": "", "stderr": "boom", "returncode": 1})())
    rep = seat.Report()
    seat.probe_mailbox(rep)
    assert rep.rows[-1][:3] == ("平台信箱未读", "UNREACH", "读不到未读数")
