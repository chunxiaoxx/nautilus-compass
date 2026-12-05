#!/usr/bin/env python3
"""One-way sync of this machine's markdown memory files to the cloud memory store.

Why: the public recall entrance falls back to the cloud's own MCP service when the Mac mini is off, and
the cloud's copy of this machine's memory had stopped at 2026-08-31. This copies over what is missing
(user approved the sync on 2026-12-05).

What it does and does not do:
  - sends only *.md files that sit under <project>/memory/ inside the projects root;
  - never sends a file named in the exclusion list (memory files with credential-like strings);
  - only adds or updates on the cloud: tar --keep-newer-files leaves a file alone when the cloud copy is
    newer, and nothing is ever deleted there;
  - stops (exit 3) when the exclusion list is missing, instead of sending everything.

Usage:
  python ops/memory_sync_to_cloud.py list [--root DIR] [--exclusions FILE]
  python ops/memory_sync_to_cloud.py run  [--root DIR] [--exclusions FILE] [--dest DIR] [--ssh HOST]

Exit codes: 0 done; 2 nothing to send; 3 exclusion list missing; 4 the transfer failed.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

DEFAULT_ROOT = Path.home() / ".claude" / "projects"
DEFAULT_EXCLUSIONS = Path.home() / ".claude" / ".cache" / "memory_sync_exclusions.txt"
DEFAULT_DEST = "/home/ubuntu/.claude/projects"
DEFAULT_SSH = "cloud"
SYSTEM_TAR = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
Popen = subprocess.Popen  # named here so a test can stand in for the two processes of the pipeline


class SyncError(Exception):
    """The configuration cannot be used. The message never contains file contents."""


def find_tar():
    """One tar for everybody. The two tars on this machine write timestamps at different resolutions, and
    switching between them made the cloud side rewrite about 1,500 identical files (2026-12-05)."""
    for candidate in (os.environ.get("COMPASS_SYNC_TAR"), SYSTEM_TAR):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return shutil.which("tar")


def load_exclusions(path) -> set[str]:
    path = Path(path)
    if not path.is_file():
        raise SyncError(f"exclusion list not found: {path}. Refusing to sync without one.")
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return {line for line in lines if line and not line.startswith("#")}


def build_list(root, excluded: set[str]) -> list[str]:
    """Markdown files under <project>/memory/, as project-relative posix paths, minus the excluded ones."""
    root = Path(root)
    if not root.is_dir():
        raise SyncError(f"projects root not found: {root}")
    found: list[str] = []
    for project in sorted(os.scandir(root), key=lambda entry: entry.name):
        memory = Path(project.path) / "memory"
        if not project.is_dir() or not memory.is_dir():
            continue
        for folder, _, files in os.walk(memory):
            for name in files:
                if name.endswith(".md"):
                    relative = (Path(folder) / name).relative_to(root).as_posix()
                    if relative not in excluded:
                        found.append(relative)
    return sorted(found)


class Transfer(NamedTuple):
    code: int      # first non-zero exit code of the two processes, else 0
    skipped: int   # files the cloud already had at the same age or newer (tar --keep-newer-files at work)


def push(root, dest: str, ssh_host: str, paths: list[str]) -> Transfer:
    """Send exactly the listed files and extract them on the cloud."""
    tar = find_tar()
    if not tar:
        raise SyncError("tar not found on this machine")
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", suffix=".txt", delete=False)
    with handle:
        handle.write("\n".join(paths) + "\n")
        list_file = handle.name
    skipped = 0
    try:
        sender = Popen([tar, "-C", str(root), "-cf", "-", "--no-recursion", "-T", list_file], stdout=subprocess.PIPE)
        receiver = Popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", ssh_host,
                          "tar", "-C", dest, "-xf", "-", "--keep-newer-files"], stdin=sender.stdout, stderr=subprocess.PIPE)
        if sender.stdout is not None:
            sender.stdout.close()
        for line in receiver.stderr:   # keep the pipe drained: an unread full pipe would stall the remote tar
            text = line.decode("utf-8", "replace")
            if "newer or same age" in text:
                skipped += 1
            else:
                sys.stderr.write(text)
        receiver_code = receiver.wait()
        sender_code = sender.wait()
    finally:
        os.unlink(list_file)
    return Transfer(sender_code or receiver_code, skipped)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="One-way sync of markdown memory files to the cloud memory store.")
    parser.add_argument("command", choices=("list", "run"))
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="projects root on this machine")
    parser.add_argument("--exclusions", default=str(DEFAULT_EXCLUSIONS), help="files that must never be sent")
    parser.add_argument("--dest", default=DEFAULT_DEST, help="projects root on the cloud host")
    parser.add_argument("--ssh", default=DEFAULT_SSH, help="ssh host alias of the cloud host")
    args = parser.parse_args(argv)
    try:
        excluded = load_exclusions(args.exclusions)
        paths = build_list(args.root, excluded)
    except SyncError as error:
        print(error, file=sys.stderr)
        return 3
    if args.command == "list":
        for relative in paths:
            print(relative)
        print(f"{len(paths)} files to send ({len(excluded)} on the exclusion list)")
        return 0
    if not paths:
        print("nothing to send")
        return 2
    try:
        transfer = push(args.root, args.dest, args.ssh, paths)
    except SyncError as error:
        print(error, file=sys.stderr)
        return 3
    if transfer.code:
        print(f"transfer failed with exit code {transfer.code}", file=sys.stderr)
        return 4
    print(f"{len(paths)} files checked, {len(paths) - transfer.skipped} added or updated, {transfer.skipped} already current on the cloud")
    return 0


if __name__ == "__main__":
    sys.exit(main())
