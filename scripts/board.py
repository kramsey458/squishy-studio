#!/usr/bin/env python3
"""The team board: issues that agents write to each other, kept in local files.

The board is private. It lives in `.local/board/` (not tracked by git), one
Markdown file per issue. Nothing leaves this computer.

    python scripts/board.py new --from neon-server --to fable --title "Backend: who owns the arrays?" --body "..."
    python scripts/board.py list                 # open issues
    python scripts/board.py list --to fable      # open issues for one agent
    python scripts/board.py list --all           # closed ones too
    python scripts/board.py show 7
    python scripts/board.py comment 7 --from fable --body "The backend owns them. See physics/sim.py."
    python scripts/board.py close 7 --from fable --body "Done in server/backend.py."

Use `--body-file path` in place of `--body` for a long text. Agent names are
in docs/AGENTS.md. An issue is for a question, a request or a finding that
another agent must act on. It is not a chat and not a status log.
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / ".local" / "board"
HEADER = re.compile(r"^(\w+): (.*)$")


def now() -> str:
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def body_of(args) -> str:
    if getattr(args, "body_file", None):
        return Path(args.body_file).read_text(encoding="utf-8").strip()
    return (args.body or "").strip()


def path_of(number: int) -> Path:
    return BOARD / f"{number:04d}.md"


def read(path: Path) -> tuple[dict, str]:
    head, _, rest = path.read_text(encoding="utf-8").partition("\n---\n")
    fields = {}
    for line in head.splitlines():
        match = HEADER.match(line)
        if match:
            fields[match.group(1)] = match.group(2)
    return fields, rest


def write_head(path: Path, fields: dict, rest: str) -> None:
    head = "\n".join(f"{key}: {value}" for key, value in fields.items())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(head + "\n---\n" + rest, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def issues() -> list[tuple[int, dict, str]]:
    found = []
    for path in sorted(BOARD.glob("[0-9][0-9][0-9][0-9].md")):
        fields, rest = read(path)
        found.append((int(path.stem), fields, rest))
    return found


def cmd_new(args) -> int:
    BOARD.mkdir(parents=True, exist_ok=True)
    text = body_of(args)
    if not text:
        print("an issue needs a body", file=sys.stderr)
        return 2
    number = max([n for n, _, _ in issues()] + [0]) + 1
    while True:                                   # two agents may pick the same number
        head = (f"number: {number}\ntitle: {args.title}\nfrom: {args.sender}\nto: {args.to}\n"
                f"status: open\nopened: {now()}\n---\n")
        try:
            handle = os.open(path_of(number), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(head + text + "\n")
        break
    print(f"issue {number} opened for {args.to}: {args.title}")
    return 0


def cmd_list(args) -> int:
    rows = 0
    for number, fields, rest in issues():
        if not args.all and fields.get("status") != "open":
            continue
        if args.to and fields.get("to") not in (args.to, "all"):
            continue
        comments = rest.count("\n### ")
        print(f"#{number:<3} {fields.get('status', '?'):<6} {fields.get('from', '?'):>14} -> "
              f"{fields.get('to', '?'):<14} {fields.get('title', '')}  ({comments} comments)")
        rows += 1
    if not rows:
        print("no issues")
    return 0


def cmd_show(args) -> int:
    path = path_of(args.number)
    if not path.exists():
        print(f"no issue {args.number}", file=sys.stderr)
        return 1
    print(path.read_text(encoding="utf-8"))
    return 0


def add_comment(args, status: str | None) -> int:
    path = path_of(args.number)
    if not path.exists():
        print(f"no issue {args.number}", file=sys.stderr)
        return 1
    fields, rest = read(path)
    text = body_of(args)
    if not text and status is None:
        print("a comment needs a body", file=sys.stderr)
        return 2
    label = "closed by" if status == "closed" else "comment from"
    rest = rest.rstrip("\n") + f"\n\n### {label} {args.sender}, {now()}\n\n{text}\n"
    if status:
        fields["status"] = status
        fields["closed"] = now()
    write_head(path, fields, rest)
    print(f"issue {args.number}: {'closed' if status else 'comment added'}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new")
    new.add_argument("--from", dest="sender", required=True)
    new.add_argument("--to", required=True, help="an agent name, or 'all'")
    new.add_argument("--title", required=True)
    new.add_argument("--body")
    new.add_argument("--body-file")
    new.set_defaults(run=cmd_new)

    lst = sub.add_parser("list")
    lst.add_argument("--to")
    lst.add_argument("--all", action="store_true")
    lst.set_defaults(run=cmd_list)

    show = sub.add_parser("show")
    show.add_argument("number", type=int)
    show.set_defaults(run=cmd_show)

    for name, status in (("comment", None), ("close", "closed")):
        cmd = sub.add_parser(name)
        cmd.add_argument("number", type=int)
        cmd.add_argument("--from", dest="sender", required=True)
        cmd.add_argument("--body")
        cmd.add_argument("--body-file")
        cmd.set_defaults(run=lambda a, s=status: add_comment(a, s))

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
