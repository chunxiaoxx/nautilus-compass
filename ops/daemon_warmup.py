#!/usr/bin/env python3
"""Warm the memory daemon's retrieval pool after it (re)starts, so the first recall of a session is fast.

Why: the recall hook gives up after 45 s, while the first recall on a cold daemon takes about 100 s on this
laptop (measured 2026-12-06 after slimming the pool; 277 s before). A warm-up recall right after a start makes
the hook's call a fast one. Run from the watchdog task every ten minutes; a warm pool answers in well under a
second, so the cost is negligible. Always exits 0 (fail-soft): the watchdog script is what restarts the daemon.

Usage: python -I daemon_warmup.py [project ...]     (default: the nautilus-compass project)
"""
import json
import socket
import sys
import time
from pathlib import Path

TOKEN_FILE = Path.home() / ".claude" / ".cache" / "compass_daemon_token"
DEFAULT_PROJECTS = ("C--Users-chunx-Projects-nautilus-compass",)
HOST, PORT = "127.0.0.1", 9876
LISTEN_WAIT_S, REQUEST_TIMEOUT_S = 150.0, 240.0


def ask(request, timeout):
    request = dict(request, token=TOKEN_FILE.read_text(encoding="utf-8").strip())
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect((HOST, PORT))
        sock.sendall(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf.decode("utf-8", "replace"))


def main():
    deadline = time.monotonic() + LISTEN_WAIT_S
    while True:
        try:
            ask({"action": "ping"}, 5.0)
            break
        except OSError:
            if time.monotonic() > deadline:
                print("daemon not listening; the watchdog will start it")
                return 0
            time.sleep(3.0)
    for project in sys.argv[1:] or DEFAULT_PROJECTS:
        started = time.monotonic()
        try:
            reply = ask({"action": "recall", "project": project, "query": "预热 · 检索池就绪检查", "top_k": 1}, REQUEST_TIMEOUT_S)
            hits = len(reply.get("recall") or reply.get("hits") or [])
            print("%s %s: %.1fs, ok=%s, hits=%d" % (time.strftime("%H:%M:%S"), project, time.monotonic() - started, reply.get("ok"), hits))
        except Exception as exc:   # never fail the task; say what happened
            print("%s %s: warm-up failed after %.1fs: %s" % (time.strftime("%H:%M:%S"), project, time.monotonic() - started, type(exc).__name__))
    return 0


if __name__ == "__main__":
    sys.exit(main())
