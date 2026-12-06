"""ops/daemon_warmup.py — the warm-up recall that keeps the first recall of a session fast.

What must hold: it always exits 0 (the watchdog, not this script, is what restarts the daemon); when nothing
listens it says so and gives up without waiting forever; when a daemon answers it asks it for one recall per
project and reports how long that took and how many hits came back.
"""
import importlib.util
import json
import socket
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("daemon_warmup", REPO / "ops" / "daemon_warmup.py")
dw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dw)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_nothing_listening_gives_up_quietly(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dw, "TOKEN_FILE", tmp_path / "token")
    (tmp_path / "token").write_text("t", encoding="utf-8")
    monkeypatch.setattr(dw, "PORT", free_port())
    monkeypatch.setattr(dw, "LISTEN_WAIT_S", 0.0)
    assert dw.main() == 0
    assert "not listening" in capsys.readouterr().out


def test_answers_one_recall_per_project_and_reports_latency(tmp_path, monkeypatch, capsys):
    (tmp_path / "token").write_text("secret-token", encoding="utf-8")
    monkeypatch.setattr(dw, "TOKEN_FILE", tmp_path / "token")
    port, seen = free_port(), []
    ready = threading.Event()

    class _Handler(threading.Thread):
        daemon = True

        def run(self):
            with socket.socket() as server:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind(("127.0.0.1", port))
                server.listen(4)
                ready.set()
                server.settimeout(10)
                while len(seen) < 2:
                    try:
                        conn, _ = server.accept()
                    except OSError:
                        break
                    with conn:
                        buf = b""
                        while b"\n" not in buf:
                            chunk = conn.recv(4096)
                            if not chunk:
                                break
                            buf += chunk
                        if not buf:
                            continue
                        request = json.loads(buf)
                        seen.append(request)
                        reply = {"ok": True} if request["action"] == "ping" else {"ok": True, "recall": [{"path": "a.md"}]}
                        conn.sendall(json.dumps(reply).encode() + b"\n")

    _Handler().start()
    assert ready.wait(5)
    monkeypatch.setattr(dw, "PORT", port)
    monkeypatch.setattr(dw.sys, "argv", ["daemon_warmup.py"])       # no project given: the default one is warmed
    assert dw.main() == 0
    out = capsys.readouterr().out
    assert [r["action"] for r in seen] == ["ping", "recall"]
    assert seen[0]["token"] == "secret-token" and seen[1]["token"] == "secret-token"   # token travels in the request only
    assert seen[1]["project"] == dw.DEFAULT_PROJECTS[0]
    assert "secret-token" not in out and "hits=1" in out
