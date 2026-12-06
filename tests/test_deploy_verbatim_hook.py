"""ops/deploy_verbatim_to_plugin.py — the hook it writes for the plugin checkout, run for real under bash.

The hook is the one piece of compass that runs on every prompt, so its order of work is pinned here, with stand-ins
for the two recall programs and for the daemon. What must hold: the original-text recall runs every turn, also
inside the throttle window and also when the daemon does not answer (before 2026-12-06 evening the window check and
the daemon probe exited the whole hook first, so ten minutes after any card recall nothing was injected at all);
the card recall runs only when the original text had no hit, the window is over and the daemon answered; a card
recall killed by the timeout leaves a stamp that lets the next try come one minute later, not ten; every turn that
reaches the card recall leaves one line in the outcome log; deploying twice changes nothing.
"""
import importlib.util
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
OLD_HOOK = REPO / "tests" / "fixtures" / "hook_before_verbatim_20261206.sh"
_spec = importlib.util.spec_from_file_location("deploy_verbatim_under_test", REPO / "ops" / "deploy_verbatim_to_plugin.py")
deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy)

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
    shutil.copy(OLD_HOOK, plugin / "hook.sh")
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
        """Deploy into the sandbox and make the hook testable: a known interpreter, a short timeout, a chosen daemon port."""
        sandbox_deploy()
        text = (plugin / "hook.sh").read_text(encoding="utf-8")
        text = text.replace('PYTHON=""\n', f'PYTHON="{posix(sys.executable)}"\n', 1)
        text = text.replace("_L3_TIMEOUT=45", f"_L3_TIMEOUT={timeout_s}", 1)
        text = text.replace("127.0.0.1',9876", f"127.0.0.1',{daemon_port}", 1)
        (plugin / "hook.sh").write_text(text, encoding="utf-8", newline="\n")
        return plugin / "hook.sh"

    def sandbox_deploy():
        return deploy.deploy_hook(plugin)

    def run(hit, cards="ok", stamp_age=None, session="s1"):
        if stamp_age is not None:
            state.mkdir(parents=True, exist_ok=True)
            (state / f"{session}.json").write_text(json.dumps({"ts": time.time() - stamp_age}), encoding="utf-8")
        calls.write_text("", encoding="utf-8")
        env = dict(os.environ, HOME=posix(home), STATE_DIR=posix(state), CALLS=posix(calls),
                   HIT="1" if hit else "", CARDS=cards)
        done = subprocess.run(["bash", posix(plugin / "hook.sh")], input=json.dumps({"session_id": session, "prompt": PROMPT}),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, env=env)
        made = calls.read_text(encoding="utf-8").split()
        return done, made

    return SimpleNamespace(plugin=plugin, build=build, deploy=sandbox_deploy, run=run, state=state, port=port, calls=calls)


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
    assert "verbatim" in hook.read_text(encoding="utf-8")
    done, made = sandbox.run(hit=True)
    assert "nautilus-compass-verbatim" in done.stdout and "原话命中 qqq" in done.stdout
    assert made == ["verbatim"]
    assert not sandbox.state.exists() and outcomes(sandbox.plugin) == []


def test_inside_the_throttle_window_the_original_text_still_runs(sandbox):
    sandbox.build(sandbox.port)
    done, made = sandbox.run(hit=True, stamp_age=0)     # a card recall ran seconds ago
    assert "节流窗内" in done.stdout and "nautilus-compass-verbatim" in done.stdout and done.returncode == 0
    assert made == ["verbatim"]


def test_without_a_hit_the_cards_are_asked_and_leave_a_stamp_and_an_outcome(sandbox):
    sandbox.build(sandbox.port)
    with pong(sandbox.port):
        done, made = sandbox.run(hit=False)
    assert "卡片召回 stand-in" in done.stdout and made == ["verbatim", "cards"]
    assert 0 <= stamp_age_seconds(sandbox.state) < 10
    assert [row["rc"] for row in outcomes(sandbox.plugin)] == [0] and outcomes(sandbox.plugin)[0]["session"] == "s1"


def test_a_timed_out_card_recall_lets_the_next_try_come_a_minute_later(sandbox):
    sandbox.build(sandbox.port, timeout_s=1)
    with pong(sandbox.port):
        done, made = sandbox.run(hit=False, cards="hang")
        assert done.returncode == 0 and "一分钟后重试" in done.stdout and made == ["verbatim", "cards"]
        assert 500 <= stamp_age_seconds(sandbox.state) <= 590           # ten-minute window, one minute left
        assert [row["rc"] for row in outcomes(sandbox.plugin)] == [124]
        done, made = sandbox.run(hit=True)                              # at once: cards are still held off, original text is not
        assert "节流窗内" in done.stdout and "nautilus-compass-verbatim" in done.stdout and made == ["verbatim"]
        done, made = sandbox.run(hit=False, stamp_age=700)              # the minute is over: cards are asked again
        assert "卡片召回 stand-in" in done.stdout and made == ["verbatim", "cards"]
    assert [row["rc"] for row in outcomes(sandbox.plugin)] == [124, 0]


def test_a_daemon_that_does_not_answer_skips_the_cards_but_not_the_original_text(sandbox):
    sandbox.build(sandbox.port)                     # nothing listens on that port
    done, made = sandbox.run(hit=False)             # original text ran first and found nothing
    assert "daemon 未就绪" in done.stdout and made == ["verbatim"] and not sandbox.state.exists()
    assert done.returncode == 0 and outcomes(sandbox.plugin) == []        # the cards were never reached: nothing logged
    done, made = sandbox.run(hit=True)              # with a hit the daemon is not even asked
    assert "nautilus-compass-verbatim" in done.stdout and "daemon" not in done.stdout and made == ["verbatim"]


def test_deploying_twice_changes_nothing(sandbox):
    assert "rebuilt" in sandbox.deploy()
    hook = sandbox.plugin / "hook.sh"
    text = hook.read_text(encoding="utf-8")
    assert "already" in sandbox.deploy()
    assert hook.read_text(encoding="utf-8") == text
    assert (sandbox.plugin / "hook.sh.bak-20261206-verbatim").read_text(encoding="utf-8") == OLD_HOOK.read_text(encoding="utf-8")


def test_a_hook_that_drifted_from_what_this_script_writes_is_rebuilt(sandbox):
    sandbox.deploy()
    hook = sandbox.plugin / "hook.sh"
    guard = 'if [ -z "${VH:-}" ] && [ -z "${CARDS_SKIP:-}" ]; then'
    drifted = hook.read_text(encoding="utf-8").replace(guard, 'if [ -z "${VH:-}" ] || [ -z "${CARDS_SKIP:-}" ]; then', 1)
    assert drifted != hook.read_text(encoding="utf-8")
    hook.write_text(drifted, encoding="utf-8", newline="\n")
    assert "rebuilt" in sandbox.deploy()                # compared with the template every time, never taken on trust
    assert hook.read_text(encoding="utf-8") != drifted and hook.read_text(encoding="utf-8").count(guard) == 2


def test_a_hook_without_the_expected_shape_is_left_alone(sandbox):
    odd = sandbox.plugin / "hook.sh"
    odd.write_text("#!/bin/bash\necho nothing to see\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError):
        deploy.deploy_hook(sandbox.plugin)
    assert odd.read_text(encoding="utf-8") == "#!/bin/bash\necho nothing to see\n"
