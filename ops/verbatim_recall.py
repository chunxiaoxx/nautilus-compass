#!/usr/bin/env python3
"""Recall over the original text of past sessions — the transcript files themselves, not distilled cards.

What gets indexed: what was actually said. Human prompts and the assistant's own words, taken verbatim from the
transcript jsonl files under ~/.claude/projects/<project>/, with the place they came from (file, line, time).
What is left out on purpose: tool output, tool calls, thinking, hook injections wrapped in <system-reminder>,
API error messages, meta records, compact summaries and subagent side-chains. Nothing is summarised or rewritten.

Search is lexical (BM25 over words and Chinese character bigrams) so it runs anywhere with no model and no daemon.
The index is a per-project cache under ~/.claude/.cache/verbatim/; each transcript is parsed once and only its
appended tail afterwards, unless it was rewritten.

Usage:
  python ops/verbatim_recall.py "<query>" [--project NAME] [--days N] [--role user|assistant]
                                 [--contains TEXT] [--top N] [--full] [--rebuild]
  --days 0 (default) means no date limit. Exit code 0 when something was found, 1 when nothing was.
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".claude" / "projects"
CACHE_DIR = Path.home() / ".claude" / ".cache" / "verbatim"
SYSTEM_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
WORD = re.compile(r"[A-Za-z0-9_]+")
CJK_RUN = re.compile(r"[㐀-䶿一-鿿豈-﫿]+")
K1, B = 1.5, 0.75


def clean_text(text: str) -> str:
    text = SYSTEM_REMINDER.sub("", text or "").replace("\r\n", "\n").strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def turn_from_record(record: dict, src: str, line_no: int) -> dict | None:
    """One thing somebody said, verbatim, with its coordinates; None for everything else."""
    if record.get("type") not in ("user", "assistant"):
        return None
    if record.get("isMeta") or record.get("isSidechain") or record.get("isCompactSummary") or record.get("isApiErrorMessage"):
        return None
    message = record.get("message")
    if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
        return None
    content = message.get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = [block.get("text") or "" for block in content if isinstance(block, dict) and block.get("type") == "text"]
    else:
        return None
    text = clean_text("\n".join(parts))
    if not text:
        return None
    return {"src": src, "line": line_no, "ts": str(record.get("timestamp") or ""), "role": message["role"], "text": text}


def _read_tail(path: Path, start: int, first_line: int) -> tuple[list[dict], int, int]:
    with open(path, "rb") as handle:
        handle.seek(start)
        data = handle.read()
    pieces = data.split(b"\n")[:-1]     # drop the tail: empty when the last record is complete, partial while one is being written
    turns, offset = [], start
    for number, raw in enumerate(pieces, first_line):
        offset += len(raw) + 1
        try:
            record = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        turn = turn_from_record(record, path.name, number)
        if turn:
            turns.append(turn)
    return turns, offset, data.count(b"\n")


def extract_turns(path: Path, start: int = 0, first_line: int = 1) -> tuple[list[dict], int]:
    """Turns from one transcript, reading from `start`. Returns them with the offset after the last complete
    line; a record still being written (no trailing newline yet) is left for the next run."""
    turns, offset, _ = _read_tail(path, start, first_line)
    return turns, offset


def project_name_for(path: Path) -> str:
    """The directory name Claude Code uses for a project folder: separators and the drive colon become dashes.
    A worktree under <repo>/.claude/worktrees/<name> counts as the repository: the session's transcripts are filed
    under the repository, so a hook that stands in the worktree must look there, not in an empty worktree project."""
    resolved = path.resolve()
    parts = resolved.parts
    for number, part in enumerate(parts):
        if part == "worktrees" and number and parts[number - 1] == ".claude":
            resolved = Path(*parts[:number - 1])
            break
    return re.sub(r"[^A-Za-z0-9]", "-", str(resolved))


def _epoch(ts: str) -> int:
    try:
        return calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError):
        return 0


def build_index(project: str, root: Path | None = None) -> tuple[list[dict], dict]:
    """All turns of a project in time order. Each transcript is read in full once, then only its appended tail;
    a file that shrank or was rewritten in place is read again in full."""
    directory, cache = (DEFAULT_ROOT if root is None else Path(root)) / project, CACHE_DIR / f"{project}.json"
    state = {"sources": {}, "by_src": {}}
    if cache.is_file():
        try:
            loaded = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("sources"), dict) and isinstance(loaded.get("by_src"), dict):
                state = loaded
        except (OSError, ValueError):
            pass
    sources, by_src, stats = state["sources"], dict(state["by_src"]), Counter()
    changed = False
    for path in sorted(directory.glob("*.jsonl")) if directory.is_dir() else []:
        info = path.stat()
        known = sources.get(path.name)
        if known and info.st_size == known["offset"] and info.st_mtime == known["mtime"]:
            stats["reused"] += 1
            continue
        first_line = 1
        if known and info.st_size > known["offset"] and info.st_mtime >= known["mtime"]:
            first_line = known["lines"] + 1
            turns, offset, newlines = _read_tail(path, known["offset"], first_line)
            by_src[path.name] = by_src.get(path.name, []) + turns
            stats["extended"] += 1
            lines = known["lines"] + newlines
        else:
            turns, offset, lines = _read_tail(path, 0, first_line)
            by_src[path.name] = turns
            stats["rebuilt" if known else "new"] += 1
        sources[path.name] = {"size": info.st_size, "offset": offset, "lines": lines, "mtime": info.st_mtime}
        changed = True
    turns = sorted((turn for rows in by_src.values() for turn in rows), key=lambda turn: (_epoch(turn["ts"]), turn["src"], turn["line"]))
    stats["files"] = len(sources)
    if changed:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps({"sources": sources, "by_src": by_src}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache)
    return turns, {name: stats.get(name, 0) for name in ("files", "reused", "extended", "rebuilt", "new")}


def tokenize(text: str) -> list[str]:
    tokens = [word.lower() for word in WORD.findall(text)]
    for run in CJK_RUN.findall(text):
        tokens.extend(run)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def search(turns: list[dict], query: str, days: int = 0, role: str | None = None, contains: str | None = None,
           top: int = 5, now: float | None = None, min_coverage: float = 0.0) -> list[dict]:
    """BM25 over the turns' own words, weighted towards turns that cover more of the query. Each hit also
    carries `coverage` (the share of the query's words it contains); a minimum coverage keeps out turns that
    merely share one common word with a long prompt."""
    moment = time.time() if now is None else now
    cutoff = 0 if not days or days < 0 else moment - days * 86400
    candidates = [turn for turn in turns
                  if (not role or turn["role"] == role) and (not contains or contains in turn["text"])
                  and (not cutoff or _epoch(turn["ts"]) >= cutoff or not turn["ts"])]
    wanted = set(tokenize(query))
    if not wanted or not candidates:
        return []
    tokens = [tokenize(turn["text"]) for turn in candidates]
    frequency = Counter()
    for row in tokens:
        frequency.update(set(row))
    total = len(candidates)
    average = sum(len(row) for row in tokens) / total
    hits = []
    for turn, row in zip(candidates, tokens):
        counts = Counter(row)
        matched = [word for word in wanted if word in counts]
        if not matched:
            continue
        length = len(row) or 1
        score = 0.0
        for word in matched:
            inverse = math.log(1 + (total - frequency[word] + 0.5) / (frequency[word] + 0.5))
            score += inverse * counts[word] * (K1 + 1) / (counts[word] + K1 * (1 - B + B * length / average))
        coverage = len(matched) / len(wanted)
        score *= 0.25 + 0.75 * coverage
        if coverage >= min_coverage:
            hits.append(dict(turn, score=round(score, 4), coverage=round(coverage, 3)))
    hits.sort(key=lambda hit: (-hit["score"], -_epoch(hit["ts"]), hit["src"], hit["line"]))   # equal score: the newer remark first
    return hits[:top]


def format_hits(hits: list[dict], project: str, width: int = 600) -> str:
    lines = []
    for hit in hits:
        text = hit["text"] if width <= 0 else hit["text"][:width] + ("…" if len(hit["text"]) > width else "")
        lines.append(f"[{hit['ts'][:19]}Z] {hit['role']} · {project}/{hit['src']}:{hit['line']} · score {hit['score']:.2f} · coverage {hit.get('coverage', 1):.2f}")
        lines.append(text)
    return "\n".join(lines)


EXTRA_SOURCES = {
    # key: (module name, file next to this one, how many cached items the reader reports)
    "mail": ("compass_verbatim_mail", "verbatim_mail.py", lambda m: f"{len(m.all_turns())} messages from {len(m.tracked_threads())} threads"),
    "github": ("compass_verbatim_github", "verbatim_github.py", lambda m: f"{len(m.all_turns())} entries from {len(m.tracked())} issues"),
    "platform": ("compass_verbatim_platform", "verbatim_platform.py", lambda m: f"{len(m.all_turns())} letters"),
    "repo": ("compass_verbatim_repo", "verbatim_repo.py",
             lambda m: f"{len(m.all_turns())} chunks of documents in {m.roots_label()}"),
}
_EXTRA: dict = {}


def _extra_module(key: str):
    """The cache reader of one extra source (mail, github, platform), loaded once. `all` means every source together."""
    if key not in _EXTRA:
        import importlib.util as _ilu
        name, filename, _ = EXTRA_SOURCES[key]
        spec = _ilu.spec_from_file_location(name, Path(__file__).with_name(filename))
        _EXTRA[key] = _ilu.module_from_spec(spec)
        spec.loader.exec_module(_EXTRA[key])
    return _EXTRA[key]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Recall over the original text of past sessions, email threads, issue threads and platform letters.")
    parser.add_argument("query")
    parser.add_argument("--project", default=None, help="project directory name under ~/.claude/projects (default: this folder)")
    parser.add_argument("--days", type=int, default=0, help="only turns from the last N days (0 = no limit)")
    parser.add_argument("--role", choices=("user", "assistant", "inbound", "outbound"), default=None)
    parser.add_argument("--contains", default=None, help="the turn must contain this text")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--min-coverage", type=float, default=0.0,
                        help="only turns containing at least this share of the query's words (e.g. 0.6 for automatic injection)")
    parser.add_argument("--source", choices=("sessions", "mail", "github", "platform", "repo", "all"), default="sessions",
                        help="sessions = transcript files (default); mail / github / platform = local caches of the original text (no network); "
                             "repo = documents of the checkout being worked in; all = everything")
    parser.add_argument("--full", action="store_true", help="print whole turns instead of the first 600 characters")
    parser.add_argument("--rebuild", action="store_true", help="drop the cache and read every transcript again")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    project = args.project or project_name_for(Path.cwd())
    if args.rebuild:
        (CACHE_DIR / f"{project}.json").unlink(missing_ok=True)
    started = time.monotonic()
    turns, stats, parts = [], {}, []
    if args.source in ("sessions", "all"):
        try:
            turns, stats = build_index(project)
        except OSError as error:
            print(f"index could not be built: {error}", file=sys.stderr)
            return 2
        parts.append(f"{len(turns)} turns from {stats.get('files', 0)} transcripts "
                     f"(read: reused {stats.get('reused', 0)}, extended {stats.get('extended', 0)}, rebuilt {stats.get('rebuilt', 0)}, new {stats.get('new', 0)})")
    for key in EXTRA_SOURCES:
        if args.source in (key, "all"):
            try:
                module = _extra_module(key)
                cached = module.all_turns()
            except (OSError, ValueError) as error:
                print(f"{key} cache could not be read: {error}", file=sys.stderr)
                return 2
            turns = turns + cached
            parts.append(f"{key}: " + EXTRA_SOURCES[key][2](module))
    hits = search(turns, args.query, days=args.days, role=args.role, contains=args.contains, top=args.top,
                  min_coverage=args.min_coverage)
    print(f"verbatim recall · {project} · " + " · ".join(parts) + f" · {time.monotonic() - started:.1f}s · query: {args.query!r}")
    print(f"hits: {len(hits)}")
    if hits:
        print(format_hits(hits, project, width=0 if args.full else 600))
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
