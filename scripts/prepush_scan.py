#!/usr/bin/env python3
"""Pre-push hygiene scan for the public repository.

Scans every tracked file (with --staged: every staged file; with --all: also
untracked files that are not ignored) and blocks on:

* a Windows or WSL user-folder path, or the local user / machine name,
* an email address that is not on the reviewed allow list,
* a token or private key,
* a file larger than 20 MB,
* a tracked file type that must never be published (paper, bulk data).

Exit code 0 means clean. Any other exit code blocks the push.

The local user and machine names are read from the environment at run time, so
this file holds none of them. Reviewed third-party emails (for example an
author address inside a vendored licence file) go in
``scripts/prepush_allow.txt``, one exact address per line.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 20 * 1024 * 1024
ROOT = Path(__file__).resolve().parent.parent
ALLOW_FILE = Path(__file__).resolve().parent / "prepush_allow.txt"

PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>]+", re.I),
    re.compile(r"/mnt/[a-z]/Users/[^/\s\"'<>]+", re.I),
    re.compile(r"(?<![\w.])/[a-z]/Users/[^/\s\"'<>]+", re.I),
    re.compile(r"(?<![\w.])/home/[a-z_][a-z0-9_-]*"),
    re.compile(r"(?<![\w.])/ro" + r"ot/"),  # split so this file passes its own scan
]
# Generic placeholders that are fine to publish.
PATH_OK = re.compile(r"Users[\\/]+(<[^>]+>|YOU|you|USERNAME|%USERNAME%|\$\{?USER(NAME)?\}?|Public)\b")

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
EMAIL_OK = re.compile(r"@(users\.noreply\.github\.com|example\.(com|org|net))$", re.I)

TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"hf_[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

FORBIDDEN_SUFFIXES = {".pdf", ".zip", ".7z", ".tar", ".gz", ".mp4", ".webm"}


def git_files(mode: str) -> list[str]:
    if mode == "staged":
        cmd = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"]
    elif mode == "all":  # tracked, plus untracked files that are not ignored
        cmd = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    else:
        cmd = ["git", "ls-files", "-z"]
    out = subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def local_names() -> list[re.Pattern[str]]:
    names: set[str] = set()
    for key in ("USERNAME", "USER", "LOGNAME", "COMPUTERNAME", "HOSTNAME", "SCAN_EXTRA_NAMES"):
        for part in os.environ.get(key, "").split(","):
            names.add(part.strip())
    try:
        names.add(getpass.getuser())
    except Exception:
        pass
    try:
        names.add(socket.gethostname())
    except Exception:
        pass
    generic = {"", "root", "user", "runner", "ubuntu", "localhost", "admin", "administrator"}
    return [re.compile(rf"(?<![A-Za-z0-9]){re.escape(n)}(?![A-Za-z0-9])", re.I)
            for n in names if n.lower() not in generic and len(n) >= 3]


def load_allow() -> set[str]:
    if not ALLOW_FILE.exists():
        return set()
    lines = ALLOW_FILE.read_text(encoding="utf-8").splitlines()
    return {ln.strip().lower() for ln in lines if ln.strip() and not ln.startswith("#")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--staged", action="store_true", help="scan staged files only")
    ap.add_argument("--all", action="store_true",
                    help="scan tracked files and untracked files that are not ignored")
    args = ap.parse_args()

    allow = load_allow()
    names = local_names()
    hits: list[str] = []
    files = sorted(set(git_files("staged" if args.staged else "all" if args.all else "tracked")))

    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue
        size = path.stat().st_size
        if size > MAX_BYTES:
            hits.append(f"{rel}: file is {size / 1e6:.1f} MB (limit 20 MB)")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            hits.append(f"{rel}: file type {path.suffix} must not be tracked")
        for pat in names:
            if pat.search(rel):
                hits.append(f"{rel}: local user or machine name in the file name")
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary: size and type checks only
        text = data.decode("utf-8", "replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            where = f"{rel}:{lineno}"
            for pat in PATH_PATTERNS:
                for m in pat.finditer(line):
                    if not PATH_OK.search(m.group(0)):
                        hits.append(f"{where}: user-folder path")
            for pat in names:
                if pat.search(line):
                    hits.append(f"{where}: local user or machine name")
            for m in EMAIL.finditer(line):
                addr = m.group(0).lower()
                if EMAIL_OK.search(addr) or addr in allow:
                    continue
                hits.append(f"{where}: email address")
            for pat in TOKEN_PATTERNS:
                if pat.search(line):
                    hits.append(f"{where}: token or private key")

    if hits:
        # Print locations only, never the matched text.
        print(f"BLOCKED: {len(hits)} hit(s) in {len(files)} file(s)")
        for h in sorted(set(hits)):
            print("  " + h)
        return 1
    print(f"clean: {len(files)} file(s) scanned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
