#!/usr/bin/env python3
"""The repository's own documents as a verbatim source: where decisions are actually written.

Why: the handoff files, requirement lists, ops notes and startup cards are the organisation's source of truth, yet
questions about past decisions were answered from memory or not at all. This indexes them as written — in chunks
that keep their coordinates (path and first line) — so `verbatim_recall(source="repo")` can quote the line a
decision is on. Markdown is cut at headings, then at paragraph boundaries; nothing is reworded.

What is indexed: root-level *.md, ops/*.md and ops/*.json, docs/**/*.md. Left out on purpose: runtime output,
dependencies, build artifacts, checkouts inside the checkout, and any file over MAX_BYTES.

Which repository: the checkout being worked in — the folder the hook or the MCP server stands in, when it has a .git —
else this package's own checkout. Before 2026-12-06 evening it was always the package's own checkout, which on this
machine is the plugin copy: a mirror that lags behind the repository the work happens in. `COMPASS_REPO_ROOT` pins the
list (several roots separated by the platform's path separator); from the second root on, a file's coordinate carries
its repository's folder name (`repo:beta/docs/b.md`), so two repositories cannot be confused for one another.

Usage:
  python -I ops/verbatim_repo.py search "<query>" [--top 5] [--min-coverage 0.6]
  python -I ops/verbatim_repo.py show <relative path>
  python -I ops/verbatim_repo.py warm [folder ...]        # read every checkout under the folder(s) once, ahead of the hook
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

OWN_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = Path.home() / ".claude" / ".cache" / "verbatim" / "repo"
MAX_CHARS, MAX_BYTES = 1500, 2_000_000
EXCLUDED_PARTS = {"node_modules", ".git", ".claude", ".venv", "venv", "__pycache__", "runtime", "dist", "build",
                  "ali30q", "outputs", "landing", "paper", "bench", "benchmarks", "_archived_tests_20260902",
                  "_scratch_parking", "_cloud_backfill_20260824", "_v5_proof_deposit"}


def repo_files(root: Path) -> list[Path]:
    """The documents worth remembering, as (path, relative path); stable order so coordinates do not move."""
    files = [p for p in sorted(root.glob("*.md"))]
    files += sorted((root / "ops").glob("*.md")) + sorted((root / "ops").glob("*.json"))
    for path in sorted((root / "docs").rglob("*.md")):
        relative = path.relative_to(root)
        if any(part in EXCLUDED_PARTS for part in relative.parts[:-1]):
            continue
        files.append(path)
    return files


def _paragraphs(lines: list[str]) -> list[tuple[int, str]]:
    """(first line number, text) for every blank-line-separated block; frontmatter is its own block."""
    blocks, current, start = [], [], None
    for number, line in enumerate(lines, 1):
        if line.strip():
            if start is None:
                start = number
            current.append(line)
        elif current:
            blocks.append((start, "\n".join(current)))
            current, start = [], None
    if current:
        blocks.append((start, "\n".join(current)))
    return blocks


def file_turns(root: Path, path: Path) -> list[dict]:
    """The file's own text in chunks: a new chunk at every heading or when the chunk would grow too long."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(path.stat().st_mtime))
    except OSError:
        return []
    src = f"repo:{path.relative_to(root).as_posix()}"
    turns: list[dict] = []

    def emit(line: int, body: str) -> None:
        body = body.strip()
        if body:
            turns.append({"src": src, "line": line, "ts": stamp, "role": "doc", "text": body, "msg_id": src})

    chunk: list[str] = []
    chunk_line, size = None, 0
    for start, block in _paragraphs(text.split("\n")):
        heading = block.lstrip().startswith("#")
        if chunk and (heading or size + len(block) > MAX_CHARS):
            emit(chunk_line, "\n\n".join(chunk))
            chunk, chunk_line, size = [], None, 0
        if len(block) > MAX_CHARS:                       # one block longer than a chunk: cut it at the limit, say so
            for offset in range(0, len(block), MAX_CHARS):
                piece = block[offset:offset + MAX_CHARS - 1]
                emit(start, piece + "…" if offset + len(piece) < len(block) else piece)
            continue
        chunk.append(block)
        chunk_line = chunk_line if chunk_line is not None else start
        size += len(block)
    if chunk:
        emit(chunk_line, "\n\n".join(chunk))
    return turns


def default_roots() -> list[Path]:
    """Which repositories' documents to keep, in order: the checkout being worked in, else this package's own."""
    pinned = [Path(part).resolve() for part in (os.environ.get("COMPASS_REPO_ROOT") or "").split(os.pathsep) if part.strip()]
    if pinned:
        return pinned
    here = Path.cwd().resolve()
    return [here if (here / ".git").exists() else OWN_ROOT.resolve()]


def roots_label() -> str:
    return " + ".join(str(root) for root in default_roots())


def build_index(root: Path | None = None) -> tuple[list[dict], dict]:
    """One repository's chunks. A file whose size and mtime are unchanged is not read again."""
    root = default_roots()[0] if root is None else Path(root)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / (hashlib.sha1(str(root).encode()).hexdigest()[:12] + ".json")
    state: dict = {}
    if cache.is_file():
        try:
            state = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
    known = state.get("files") or {}
    files, stats = {}, {"files": 0, "read": 0, "unchanged": 0}
    for path in repo_files(root):
        try:
            info = path.stat()
        except OSError:
            continue
        key = path.relative_to(root).as_posix()
        if info.st_size > MAX_BYTES:
            stats["skipped"] = stats.get("skipped", 0) + 1
            continue
        entry = known.get(key)
        if entry and entry["size"] == info.st_size and entry["mtime"] == info.st_mtime:
            files[key] = entry
            stats["unchanged"] += 1
            continue
        files[key] = {"size": info.st_size, "mtime": info.st_mtime, "turns": file_turns(root, path)}
        stats["read"] += 1
    stats["files"] = len(files)
    if stats["read"]:
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps({"root": str(root), "files": files}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache)
    turns = [turn for key in sorted(files) for turn in files[key]["turns"]]
    return turns, stats


def all_turns() -> list[dict]:
    """Every cached chunk of every root; reads only the documents that changed since the last call."""
    turns: list[dict] = []
    for number, root in enumerate(default_roots()):
        chunks = build_index(root)[0]
        if number:                                    # not the first repository: its folder name becomes part of the coordinate
            name = f"repo:{root.name}/"
            chunks = [{**chunk, "src": name + chunk["src"][len("repo:"):], "msg_id": name + chunk["msg_id"][len("repo:"):]}
                      for chunk in chunks]
        turns += chunks
    return turns


def warm(folders: list[Path]) -> list[dict]:
    """Read every checkout directly under each folder once, so the first question asked there does not pay for it.
    Returns one row of statistics per checkout; a folder that does not exist contributes nothing."""
    rows: list[dict] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for child in sorted(folder.iterdir()):
            if child.is_dir() and (child / ".git").exists():
                rows.append({"root": child.resolve(), **build_index(child)[1]})
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The repository's own documents, kept verbatim for recall.")
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--top", type=int, default=5)
    find.add_argument("--min-coverage", type=float, default=0.0)
    show = commands.add_parser("show")
    show.add_argument("path")
    warm_cmd = commands.add_parser("warm")
    warm_cmd.add_argument("folder", nargs="*", default=[str(Path.home() / "Projects")])
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.command == "warm":
        rows = warm([Path(part) for part in args.folder])
        for row in rows:
            print(f"{row['root']} · {row['files']} documents (read {row['read']}, unchanged {row['unchanged']})")
        print(f"warmed {len(rows)} checkouts")
        return 0
    turns = all_turns()
    if args.command == "show":
        mine = [t for t in turns if t["src"] == f"repo:{args.path}"]
        for turn in mine:
            print(f"--- line {turn['line']}")
            print(turn["text"])
        return 0 if mine else 1
    spec = importlib.util.spec_from_file_location("compass_verbatim_recall", Path(__file__).with_name("verbatim_recall.py"))
    recall = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(recall)
    hits = recall.search(turns, args.query, top=args.top, min_coverage=args.min_coverage)
    print(f"repo verbatim · {len(turns)} chunks · documents of {roots_label()} · hits: {len(hits)}")
    for hit in hits:
        print(f"{hit['src']}:{hit['line']} · mtime {hit['ts']} · coverage {hit.get('coverage', 1):.2f}")
        print(hit["text"][:800])
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
