#!/usr/bin/env python3
"""R28: prove that the compass service journals and nginx site logs cover at least seven days.

The four service journals are incrementally copied by cloud_facts_cron.py. nginx already rotates
its compass access/error logs through fourteen daily files; this probe reads their actual first
entries (including .gz) instead of inferring retention from a config file. It prints timestamps
and ages only, never log bodies. Exit 0 means every required source covers the requested window.
"""
from __future__ import annotations

import glob
import gzip
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

UNITS = ("compass", "compass-mcp-http", "compass-mcp-tcp", "compass-bge-daemon")
ISO = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d{4})?")
ACCESS = re.compile(r"\[(\d\d)/([A-Za-z]{3})/(\d{4}):(\d\d:\d\d:\d\d) ([+-]\d{4})\]")
ERROR = re.compile(r"(\d{4})/(\d\d)/(\d\d) (\d\d:\d\d:\d\d)")
MONTHS = {name: number for number, name in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
CLOUD_ZONE = timezone(timedelta(hours=8))       # the cloud's nginx error log has no offset; its locale is CST


@dataclass(frozen=True)
class Reading:
    name: str
    oldest: float | None
    days: float


def parse_line(line: str) -> float | None:
    """Read short-iso journal, nginx access, or nginx error time without exposing the log line."""
    hit = ISO.search(line)
    if hit:
        try:
            # Python 3.10's fromisoformat rejects +0800 (journald's short-iso); 3.11+ accepts it.
            value = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", hit.group(0))
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return None
    hit = ACCESS.search(line)
    if hit:
        day, month, year, clock, zone = hit.groups()
        try:
            stamp = datetime(int(year), MONTHS[month.title()], int(day),
                             *map(int, clock.split(":")), tzinfo=datetime.strptime(zone, "%z").tzinfo)
            return stamp.timestamp()
        except (ValueError, KeyError):
            return None
    hit = ERROR.search(line)
    if hit:
        year, month, day, clock = hit.groups()
        try:
            return datetime(int(year), int(month), int(day), *map(int, clock.split(":")), tzinfo=CLOUD_ZONE).timestamp()
        except ValueError:
            return None
    return None


def first_timestamp(path: Path) -> float | None:
    opener = gzip.open if path.suffix == ".gz" else open
    try:
        with opener(path, "rt", encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle):
                stamp = parse_line(line)
                if stamp is not None:
                    return stamp
                if number >= 29:                 # a malformed file must not make the audit read it all
                    break
    except (OSError, EOFError):
        pass
    return None


def measure(sources: dict[str, list[Path]], now: float) -> list[Reading]:
    rows = []
    for name, paths in sources.items():
        stamps = [stamp for path in paths if (stamp := first_timestamp(Path(path))) is not None]
        oldest = min(stamps) if stamps else None
        rows.append(Reading(name, oldest, (now - oldest) / 86400 if oldest is not None else -1.0))
    return rows


def verdict(rows: list[Reading], required_days: float = 7) -> tuple[bool, list[str]]:
    short = [row.name for row in rows if row.oldest is None or row.days < required_days]
    return not short, short


def iso(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, tz=CLOUD_ZONE).strftime("%Y-%m-%dT%H:%M:%S%z")


def main_for(sources: dict[str, list[Path]], now: float | None = None, required_days: float = 7) -> int:
    rows = measure(sources, time.time() if now is None else now)
    ok, short = verdict(rows, required_days)
    state = "ok" if ok else "SHORT"
    suffix = "" if ok else " short=" + ",".join(short)
    print(f"RESULT {state} required_days={required_days:g} sources={len(rows)}{suffix}")
    for row in rows:
        oldest = iso(row.oldest) if row.oldest is not None else "MISSING"
        days = f"{row.days:.1f}" if row.oldest is not None else "?"
        print(f"{row.name} oldest={oldest} days={days}")
    return 0 if ok else 1


def default_sources(out_dir: Path) -> dict[str, list[Path]]:
    sources = {unit: [out_dir / "journal" / f"{unit}.log"] for unit in UNITS}
    # compass-mcp-tcp appends to a timestamp-less file, not journald. cloud_facts_cron copies new
    # bytes with a collection timestamp; old unverifiable lines are not relabelled as new history.
    sources["compass-mcp-tcp"] = [out_dir / "journal" / "compass-mcp-tcp.file.log"]
    for kind in ("access", "error"):
        sources[f"nginx-{kind}"] = [Path(name) for name in glob.glob(f"/var/log/nginx/compass-{kind}.log*")]
    return sources


def main() -> int:
    out_dir = Path(os.environ.get("COMPASS_FACTS_DIR", "/data/compass-facts"))
    return main_for(default_sources(out_dir))


if __name__ == "__main__":
    raise SystemExit(main())
