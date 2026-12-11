"""hook.sh — the UserPromptSubmit hook that runs on every prompt, run for real under bash with stand-ins.

The hook is the one piece of compass that runs on every turn, so its order of work is pinned here: the original-text
recall runs also inside the card throttle window and also when the daemon does not answer (before 2026-12-06
evening the window check and the daemon probe exited the whole hook first, so ten minutes after any card recall
nothing was injected at all); since 2026-12-11 it also has its own short per-session window (default 3 min,
COMPASS_VERBATIM_THROTTLE_MIN, 0 = the old every-turn behavior) whose stamp is written before the query runs, so a
timed-out query still burns the window and short prompts do not; the card recall runs only when the original text
had no hit, the window is over and the daemon answered; a card recall killed by the timeout leaves a stamp that
lets the next try come one minute later, not ten; every turn that reaches the card recall leaves one line in the
outcome log.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hook.sh"

PROMPT = "常驻服务登记表里,公网召回入口怎么证明它活着"

VERBATIM_STAND_IN = '''import os, sys
with open(os.environ["CALLS"], "a", encoding="utf-8") as handle:
    handle.write("verbatim\\n")
if os.environ.get("HIT"):
    print("verbatim recall · stand-in")
    print("hits: 1")
    print("[2026-12-06T12:05:40Z] doc · proj/repo:docs/x.md:3 · 原话命中 qqq")
'''

CARDS_STAND_IN = '''import json, os, sys, time
from pathlib import Path
with open(os.environ["CALLS"], "a", encoding="utf-8") as handle:
    handle.write("cards\\n")
session = json.loads(sys.stdin.read() or "{}").get("session_id", "anon")
Path(os.environ["STATE_DIR"]).mkdir(parents=True, exist_ok=True)
(Path(os.environ["STATE_DIR"]) / f"{session}.json").write_text(json.dumps({"ts": time.time()}), encoding="utf-8")
if os.environ.get("CARDS") == "hang":
    time.sleep(8)
else:
    print("[nautilus-compass-recall] 卡片召回 stand-in")
'''


def posix(path):
    return str(path).replace("\\", "/")


@pytest.fixture
def sandbox(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash is not available on this machine")
    plugin = tmp_path / "plugin"
    (plugin / "ops").mkdir(parents=True)
    (plugin / ".cache").mkdir()
    (plugin / "ops" / "verbatim_recall.py").write_text(VERBATIM_STAND_IN, encoding="utf-8", newline="\n")
    (plugin / "recall.py").write_text(CARDS_STAND_IN, encoding="utf-8", newline="\n")
    home = tmp_path / "home"
    state = home / ".cache" / "compass_hook_throttle"
    calls = tmp_path / "calls.txt"
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()

    def build(daemon_port, timeout_s=3):
        """Put the shipped hook into the sandbox and make it testable: a known interpreter, a short timeout, a chosen daemon port."""
        text = HOOK.read_bytes().decode("utf-8").replace("\r\n", "\n")
        text = text.replace('PYTHON=""\n', f'PYTHON="{posix(sys.executable)}"\n', 1)
        text = text.replace("_L3_TIMEOUT=45", f"_L3_TIMEOUT={timeout_s}", 1)
        text = text.replace("127.0.0.1',9876", f"127.0.0.1',{daemon_port}", 1)
        (plugin / "hook.sh").write_text(text, encoding="utf-8", newline="\n")
        return plugin / "hook.sh"

    def run(hit, cards="ok", stamp_age=None, vb_stamp_age=None, session="s1"):
        if stamp_age is not None:
            state.mkdir(parents=True, exist_ok=True)
            (state / f"{session}.json").write_text(json.dumps({"ts": time.time() - stamp_age}), encoding="utf-8")
        if vb_stamp_age is not None:
            state.mkdir(parents=True, exist_ok=True)
            (state / f"{session}_vb.json").write_text(json.dumps({"ts": time.time() - vb_stamp_age}), encoding="utf-8")
        calls.write_text("", encoding="utf-8")
        env = dict(os.environ, HOME=posix(home), STATE_DIR=posix(state), CALLS=posix(calls),
                   HIT="1" if hit else "", CARDS=cards)
        done = subprocess.run(["bash", posix(plugin / "hook.sh")], input=json.dumps({"session_id": session, "prompt": PROMPT}),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, env=env)
        made = calls.read_text(encoding="utf-8").split()
        return done, made

    return SimpleNamespace(plugin=plugin, build=build, run=run, state=state, port=port, calls=calls)


class pong:
    """A stand-in for the daemon: answers every connection with something containing 'pong'."""

    def __init__(self, port):
        self.port = port
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", port))
        self.server.listen(8)
        self.server.settimeout(0.2)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.server.accept()
            except OSError:
                continue
            with conn:
                try:
                    conn.recv(1024)
                    conn.sendall(b'{"pong": true}\n')
                except OSError:
                    pass

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(timeout=3)
        self.server.close()


def stamp_age_seconds(state, session="s1"):
    return time.time() - json.loads((state / f"{session}.json").read_text(encoding="utf-8"))["ts"]


def outcomes(plugin):
    path = plugin / ".cache" / "hook_outcomes.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_original_text_runs_first_and_the_cards_are_not_asked_when_it_hits(sandbox):
    hook = sandbox.build(sandbox.port)                  # nothing listens there: the daemon stand-in is down
    done, made = sandbox.run(hit=True)
    assert done.returncode == 0 and "nautilus-compass-verbatim" in done.stdout and "原话命中 qqq" in done.stdout
    assert made == ["verbatim"]
    # since 2026-12-11 the verbatim short window (default 3 min) starts before the query runs, so a hit
    # still burns the window — what must stay empty is the *card* stamp and the outcome log
    assert (sandbox.state / "s1_vb.json").exists() and outcomes(sandbox.plugin) == []
    assert not (sandbox.state / "s1.json").exists()


def test_inside_the_throttle_window_the_original_text_still_runs(sandbox):
    sandbox.build(sandbox.port)
    done, made = sandbox.run(hit=True, stamp_age=0)     # a card recall ran seconds ago
    assert done.returncode == 0 and "节流窗内" in done.stdout and "nautilus-compass-verbatim" in done.stdout
    assert made == ["verbatim"]


def test_without_a_hit_the_cards_are_asked_and_leave_a_stamp_and_an_outcome(sandbox):
    sandbox.build(sandbox.port)
    with pong(sandbox.port):
        done, made = sandbox.run(hit=False)
        assert done.returncode == 0 and "卡片召回 stand-in" in done.stdout and made == ["verbatim", "cards"]
        assert 0 <= stamp_age_seconds(sandbox.state) < 10
        assert [row["rc"] for row in outcomes(sandbox.plugin)] == [0] and outcomes(sandbox.plugin)[0]["session"] == "s1"


def test_a_timed_out_card_recall_lets_the_next_try_come_a_minute_later(sandbox):
    sandbox.build(sandbox.port, timeout_s=1)
    with pong(sandbox.port):
        done, made = sandbox.run(hit=False, cards="hang")
        assert done.returncode == 0 and "一分钟后重试" in done.stdout and made == ["verbatim", "cards"]
        assert 500 <= stamp_age_seconds(sandbox.state) <= 590           # ten-minute window, one minute left
        assert [row["rc"] for row in outcomes(sandbox.plugin)] == [124]
        done, made = sandbox.run(hit=True)                              # at once: BOTH windows are on (the timed-out
        assert "节流窗内" in done.stdout and made == []                  # card call also burned the 3-min verbatim window)
        assert "nautilus-compass-verbatim" not in done.stdout
        done, made = sandbox.run(hit=True, vb_stamp_age=300)            # verbatim window over, cards still held off:
        assert "节流窗内" in done.stdout and "nautilus-compass-verbatim" in done.stdout and made == ["verbatim"]
        done, made = sandbox.run(hit=False, stamp_age=700, vb_stamp_age=700)  # the minute is over: cards are asked again
        assert "卡片召回 stand-in" in done.stdout and made == ["verbatim", "cards"]
    assert [row["rc"] for row in outcomes(sandbox.plugin)] == [124, 0]


def test_a_daemon_that_does_not_answer_skips_the_cards_but_not_the_original_text(sandbox):
    sandbox.build(sandbox.port)                     # nothing listens on that port
    done, made = sandbox.run(hit=False)             # original text ran first and found nothing
    assert done.returncode == 0 and "daemon 未就绪" in done.stdout and made == ["verbatim"]
    assert (sandbox.state / "s1_vb.json").exists()  # the query started the verbatim window even though it missed
    assert not (sandbox.state / "s1.json").exists()
    assert outcomes(sandbox.plugin) == []           # the cards were never reached: nothing logged
    done, made = sandbox.run(hit=True, vb_stamp_age=300)  # with a hit (and the window over) the daemon is not even asked
    assert "nautilus-compass-verbatim" in done.stdout and "daemon" not in done.stdout and made == ["verbatim"]
