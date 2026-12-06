#!/usr/bin/env python3
"""The repository's own documents as a verbatim source: where decisions are actually written.

Why: the handoff files, requirement lists, ops notes and startup cards are the organisation's source of truth, yet
questions about past decisions were answered from memory or not at all. This indexes them as written — in chunks
that keep their coordinates (path and first line) — so `verbatim_recall(source="repo")` can quote the line a
decision is on. Markdown is cut at headings, then at paragraph boundaries; nothing is reworded.

What is indexed: root-level *.md, ops/*.md and ops/*.json, docs/**/*.md. Left out on purpose: runtime output,
dependencies, build artifacts, checkouts inside the checkout, and any file over MAX_BYTES.

Usage:
  python -I ops/verbatim_repo.py search "<query>" [--top 5] [--min-coverage 0.6]
  python -I ops/verbatim_repo.py show <relative path>
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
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


def build_index(root: Path | None = None) -> tuple[list[dict], dict]:
    """Every document's chunks. A file whose size and mtime are unchanged is not read again."""
    root = DEFAULT_ROOT if root is None else Path(root)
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
    """Every cached chunk; reads only the documents that changed since the last call."""
    return build_index()[0]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The repository's own documents, kept verbatim for recall.")
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--top", type=int, default=5)
    find.add_argument("--min-coverage", type=float, default=0.0)
    show = commands.add_parser("show")
    show.add_argument("path")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    turns, stats = build_index()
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
    print(f"repo verbatim · {len(turns)} chunks from {stats['files']} documents (read {stats['read']}, unchanged {stats['unchanged']}) · hits: {len(hits)}")
    for hit in hits:
        print(f"{hit['src']}:{hit['line']} · mtime {hit['ts']} · coverage {hit.get('coverage', 1):.2f}")
        print(hit["text"][:800])
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
