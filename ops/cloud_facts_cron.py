#!/usr/bin/env python3
"""云机留一行事实(2026-12-24)。

[背景] 云机日志上限 500M,只够留约 17 小时。一个月里三次调查被它卡住(环境何时被清、坏 worker 几点起、嵌入服务
为何在 12/21 重启),每次都是事发时没人看、想查时已经没了。

做法:crontab 每 6 小时跑一次,把四个服务的状态、启动时间与重启次数,网关的请求与错误计数(来自
gateway_journal_health.py),/compass/health 的读数,两块盘的用量,写成一行 key=value 追加到数据盘上的 facts.tsv。
某个服务的启动时间比上一次变了,就把该单元还留着的日志导出一份到 events/,连同那个时刻前后十几分钟全机的日志
(疑似凭据的值打码)。另外每次运行都把四个单元日志里新增的行按 journalctl 的游标续写到 journal/<单元>.log——
云机自己的日志只留得到约 17 小时,这几个文件留全部(需求 R28:关键服务日志保留不少于 7 天)。
mcp-tcp 不写 journald,而是 append 到 .cache/mcp-tcp.log 且旧行没有时间;按字节偏移只把新增行加上采集时间后
落到 journal/compass-mcp-tcp.file.log,旧行不伪造时间。另由 cloud_log_retention.py 给审计席读六类日志的最早时间。

用法(云机 ~/nautilus-compass 里):python3 ops/cloud_facts_cron.py
输出目录默认 /data/compass-facts,可用环境变量 COMPASS_FACTS_DIR 覆盖。
退出码 0=四个服务都 active,1=有服务不在 active(这一行照样写下来),2=没写成。只读系统,只写自己的输出目录。
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

UNITS = ("compass", "compass-mcp-http", "compass-mcp-tcp", "compass-bge-daemon")
GATEWAY_KEYS = ("req", "5xx", "login_ok", "login_rej", "login_err", "nomod", "tb", "first", "last")
FACT_ORDER = (("ts",) + tuple(f"{unit}_{key}" for unit in UNITS for key in ("state", "since", "restarts"))
              + tuple(f"gw_{key}" for key in GATEWAY_KEYS)
              + ("health_ok", "health_tier", "health_degraded", "health_unreachable", "root_used_pct", "data_used_pct"))
HEADER = "# compass cloud facts · one key=value line per run of ops/cloud_facts_cron.py · since 2026-12-24"
HEALTH_URL = "http://127.0.0.1:8770/compass/health"
TCP_LOG = Path("/home/ubuntu/nautilus-compass/.cache/mcp-tcp.log")
STAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
CREDENTIAL = re.compile(r"(Bearer\s+)(?!<masked>)\S+"
                        r"|([\"']?(?:[a-z0-9_]*(?:token|secret|password|passwd|api[_-]?key))[\"']?"
                        r"\s*[=:]\s*[\"']?)(?!<masked>)[^\s,;\"'}]+", re.IGNORECASE)

_spec = importlib.util.spec_from_file_location("gateway_journal_health", Path(__file__).resolve().parent / "gateway_journal_health.py")
gjh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gjh)


def format_facts(facts: dict) -> str:
    """One line, time first, fixed key order; keys that are not in the order yet go last, sorted."""
    keys = [key for key in FACT_ORDER if key in facts] + sorted(key for key in facts if key not in FACT_ORDER)
    return " ".join(f"{key}={facts[key]}" for key in keys)


def detect_restarts(previous: dict, facts: dict) -> list[tuple[str, str]]:
    """Services whose start time is not what the previous run saw. Nothing to compare with on the first run."""
    since = (previous or {}).get("since", {})
    return [(unit, facts[f"{unit}_since"]) for unit in UNITS
            if since.get(unit) and facts.get(f"{unit}_since") not in (None, "-", since[unit])]


def mask(line: str) -> str:
    """Replace the value of anything that looks like a bearer token, token, secret, password or api key."""
    return CREDENTIAL.sub(lambda hit: (hit.group(1) or hit.group(2)) + "<masked>", line)


def parse_health(text: str) -> dict:
    try:
        doc = json.loads(text)
        components = doc["components"]
        down = sorted(name for name, state in components.items() if not (isinstance(state, dict) and state.get("reachable")))
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"health_ok": None, "health_tier": "?", "health_degraded": "unreadable", "health_unreachable": "?"}
    return {"health_ok": bool(doc.get("ok")), "health_tier": doc.get("tier") or "?",
            "health_degraded": ",".join(doc.get("degraded_reasons") or []) or "-",
            "health_unreachable": ",".join(down) or "-"}


def parse_unit(text: str) -> dict:
    """`systemctl show -p ActiveState -p ActiveEnterTimestamp -p NRestarts` for one unit."""
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    hit = STAMP.search(fields.get("ActiveEnterTimestamp", ""))
    return {"state": fields.get("ActiveState", "unknown"), "since": hit.group(0).replace(" ", "T") if hit else "-",
            "restarts": int(fields.get("NRestarts", "0") or 0)}


def append(path: Path, line: str, header: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        if fresh and header:
            handle.write(header.rstrip("\n") + "\n")
        handle.write(line.rstrip("\n") + "\n")


def load_state(out_dir: Path) -> dict:
    try:
        return json.loads((out_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(out_dir: Path, state: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "state.json").write_text(json.dumps(state, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def run(out_dir, collect_fn=None, now=None, event_fn=None, journal_fn=None, file_fn=None) -> int:
    out_dir, now, event_fn = Path(out_dir), now or _now, event_fn or export_event
    facts = dict((collect_fn or collect)(), ts=now())
    previous = load_state(out_dir)
    append(out_dir / "facts.tsv", format_facts(facts), HEADER)
    for unit, since in detect_restarts(previous, facts):
        event_fn(unit, since, out_dir)
        append(out_dir / "events.log", f"ts={facts['ts']} unit={unit} since={since}", HEADER)
    for unit in UNITS:                                       # R28: the journal keeps ~17h; these files keep everything
        (journal_fn or append_journal)(unit, out_dir)
    (file_fn or append_tcp_log)(out_dir)                     # this unit appends to a timestamp-less file, not journald
    save_state(out_dir, {"since": {unit: facts.get(f"{unit}_since") for unit in UNITS}})
    return 0 if all(facts.get(f"{unit}_state") == "active" for unit in UNITS) else 1


def append_journal(unit: str, out_dir, run=None) -> int:
    """Append what the journal has for a unit since the last run (journalctl's own cursor), credentials masked.
    The first run takes the last 26 hours, which is all journald still holds. Returns the number of lines kept."""
    run = run or subprocess.run
    folder = Path(out_dir) / "journal"
    cursor_file = folder / f"{unit}.cursor"
    cursor = cursor_file.read_text(encoding="utf-8").strip() if cursor_file.exists() else ""
    argv = ["journalctl", "-u", unit, "--no-pager", "-o", "short-iso", "--show-cursor"]
    done = run(argv + (["--after-cursor", cursor] if cursor else ["--since", "-26h"]),
               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if done.returncode and "-- No entries --" not in done.stdout + done.stderr:
        raise RuntimeError(f"journalctl failed for {unit}: exit {done.returncode}; {done.stderr.strip()[-200:]}")
    kept = [mask(line) for line in done.stdout.splitlines()
            if not line.startswith(("-- cursor: ", "-- No entries --", "-- Journal file "))]
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{unit}.log"
    if kept:
        with open(log, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(kept) + "\n")
    elif not log.exists():
        # A quiet service has no first entry for the retention probe. Record only the collector's coverage start,
        # explicitly not a service event; later empty runs leave this one factual marker alone.
        log.write_text(f"# {_now()} cloud_facts_cron: journald returned no entries; retention coverage starts here\n",
                       encoding="utf-8", newline="\n")
    new = next((line[len("-- cursor: "):] for line in done.stdout.splitlines() if line.startswith("-- cursor: ")), "")
    if new:
        cursor_file.write_text(new + "\n", encoding="utf-8", newline="\n")
    return len(kept)


def append_tcp_log(out_dir, source=TCP_LOG, now=None) -> int:
    """Timestamp new lines from mcp-tcp's timestamp-less append file, using a byte offset.

    The first run starts at the current end: old lines remain in the original file but are not
    falsely stamped with today's date. Incomplete trailing lines wait for the next run.
    """
    source, now = Path(source), now or _now
    folder = Path(out_dir) / "journal"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "compass-mcp-tcp.file.log"
    offset_file = folder / "compass-mcp-tcp.offset"
    size = source.stat().st_size
    fresh = not offset_file.exists()
    offset = size if fresh else int(offset_file.read_text(encoding="ascii").strip())
    if offset > size:                                      # the source was truncated or rotated
        offset = 0
    with source.open("rb") as handle:
        handle.seek(offset)
        raw = handle.read()
    complete = raw.rfind(b"\n") + 1
    lines = raw[:complete].decode("utf-8", errors="replace").splitlines()
    if fresh and not target.exists():
        target.write_text(f"# {now()} cloud_facts_cron: timestamp-less source; retention coverage starts here; "
                          "earlier lines stay only in the original file\n", encoding="utf-8", newline="\n")
    if lines:
        with open(target, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("".join(f"{now()} {mask(line)}\n" for line in lines))
    offset_file.write_text(f"{offset + complete}\n", encoding="ascii", newline="\n")
    return len(lines)


def collect() -> dict:
    facts = {}
    for unit in UNITS:
        for key, value in unit_state(unit).items():
            facts[f"{unit}_{key}"] = value
    for key, value in gateway_counts().items():
        facts[f"gw_{key}"] = value
    facts.update(parse_health(fetch_health()))
    facts["root_used_pct"], facts["data_used_pct"] = used_pct("/"), used_pct("/data")
    return facts


def unit_state(unit: str) -> dict:
    done = subprocess.run(["systemctl", "show", unit, "-p", "ActiveState", "-p", "ActiveEnterTimestamp", "-p", "NRestarts"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    return parse_unit(done.stdout)


def gateway_counts() -> dict:
    done = subprocess.run(["journalctl", "-u", "compass", "--since", "-26h", "--no-pager", "-o", "short-iso"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    return gjh.summarize(io.StringIO(done.stdout))


def fetch_health() -> str:
    from urllib.request import urlopen
    try:
        with urlopen(HEALTH_URL, timeout=5) as response:
            return response.read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — the gateway being unreachable is a fact to write down, not a crash
        return ""


def used_pct(path: str) -> int:
    total = shutil.disk_usage(path)
    return round(total.used * 100 / (total.used + total.free))


def event_name(unit: str, since: str) -> str:
    """No colons in file names: the cloud accepts them, Windows does not, and tests run on both."""
    return f"{unit}--{since.replace(':', '')}.log"


def context_window(since: str) -> tuple[str, str]:
    """The start time on record is after systemd's restart delay, so the kill is earlier: keep 16 minutes before, 1 after."""
    start = datetime.fromisoformat(since) - timedelta(minutes=16)
    return start.strftime("%Y-%m-%dT%H:%M:%S"), (datetime.fromisoformat(since) + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")


def export_event(unit: str, since: str, out_dir) -> Path:
    """Keep whatever the journal still holds for a service that has just (re)started, credentials masked.
    Two files: the unit's own log, and everything every unit said in the minutes around it — a SIGKILL on
    2026-12-25 left nothing in the unit's own log but "killed, status=9"."""
    target = Path(out_dir) / "events" / event_name(unit, since)
    context = target.with_name(target.name.replace(".log", ".context.log"))
    if not target.exists():
        _keep(target, ["journalctl", "-u", unit, "--since", "-27h", "--no-pager", "-o", "short-iso"],
              f"# {unit}: the 27h of journal kept when a new start at {since} was noticed · credentials masked\n")
    if not context.exists():
        start, end = context_window(since)
        _keep(context, ["journalctl", "--since", start, "--until", end, "--no-pager", "-o", "short-iso"],
              f"# every unit, {start} .. {end}: the minutes around the new start of {unit} · credentials masked · last 20000 lines\n")
    return target


def _keep(target: Path, argv: list[str], header: str) -> None:
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(mask(line) + "\n" for line in done.stdout.splitlines()[-20000:])
    target.write_text(header + body, encoding="utf-8", newline="\n")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def main() -> int:
    try:
        return run(Path(os.environ.get("COMPASS_FACTS_DIR", "/data/compass-facts")))
    except Exception as exc:  # noqa: BLE001 — a cron must not die without leaving a trace in its log
        sys.stderr.write(f"cloud facts cron failed: {type(exc).__name__}: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
