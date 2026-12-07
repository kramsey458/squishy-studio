#!/usr/bin/env python3
"""Build the static web preview into dist/preview/ (no network, deterministic).

The folder runs from any static file server, also from a sub-path such as
GitHub Pages (https://<user>.github.io/<repo>/): every URL in it is relative.

Layout of the output:
    index.html            client/index.html + preview label, preview.css and
                          src/preview_boot.js (loaded before src/main.js)
    styles.css, preview.css, src/, vendor/, assets/   the client, copied as is
    py/server/*.py        server/web_entry.py and the server modules it imports
    py/assets/boop/       boop.npz and boop.json (ToyBackend loads them)
    py/manifest.json      the py/ file list with sizes and SHA-256
    .nojekyll             GitHub Pages: serve the files as they are

The physics runs in the visitor's browser (Pyodide, loaded from jsDelivr by
src/preview_worker.js). See docs/worklog/web-preview.md.

Usage:
    python scripts/build_preview.py            # writes dist/preview/
    python scripts/build_preview.py --out DIR  # another folder (it is replaced)
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIENT_DIR = REPO_ROOT / "client"
SERVER_DIR = REPO_ROOT / "server"
BOOP_DIR = REPO_ROOT / "assets" / "boop"
DEFAULT_OUT = REPO_ROOT / "dist" / "preview"

ENTRY_MODULE = "web_entry"
# Server modules that use sockets, threads or asyncio. The browser never loads them.
FORBIDDEN_SERVER_MODULES = frozenset({"__init__", "__main__", "runtime", "transport"})
FORBIDDEN_STDLIB = frozenset({"asyncio", "threading", "socket", "selectors", "signal", "subprocess"})
BOOP_FILES = ("boop.npz", "boop.json")
CLIENT_SKIP_NAMES = frozenset({"index.html", "__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini"})
MAX_FILE_BYTES = 20 * 1024 * 1024

MAIN_SCRIPT_TAG = '<script type="module" src="./src/main.js"></script>'
STYLES_LINK = '<link rel="stylesheet" href="./styles.css" />'
CONTROLS_HINT_OPEN = '<div class="controls-hint">'
TOUCH_HINT = "One finger: grab and throw. Two fingers: turn the camera, pinch to zoom."


class BuildError(RuntimeError):
    pass


def standin_notice() -> str:
    """The label text. Its one home is STANDIN_NOTICE in server/web_entry.py."""
    tree = ast.parse((SERVER_DIR / f"{ENTRY_MODULE}.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "STANDIN_NOTICE" for t in node.targets
        ):
            value = ast.literal_eval(node.value)
            if isinstance(value, str) and value:
                return value
    raise BuildError("STANDIN_NOTICE not found in server/web_entry.py")


def server_closure(entry: str = ENTRY_MODULE) -> list[str]:
    """Names of the server modules that ``entry`` imports, directly or not (sorted).

    Fails when the closure reaches a socket/thread module of the server or
    imports a forbidden standard library module at any level.
    """
    seen: set[str] = set()
    todo = [entry]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        if name in FORBIDDEN_SERVER_MODULES:
            raise BuildError(f"server/{entry}.py must not import server/{name}.py")
        path = SERVER_DIR / f"{name}.py"
        if not path.is_file():
            raise BuildError(f"missing server module: server/{name}.py")
        seen.add(name)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level == 1:
                    if node.module:
                        todo.append(node.module.split(".")[0])
                    else:
                        todo.extend(a.name for a in node.names)
                elif node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    if top == "server":
                        parts = node.module.split(".")
                        if len(parts) > 1:
                            todo.append(parts[1])
                    elif top in FORBIDDEN_STDLIB:
                        raise BuildError(f"server/{name}.py imports {top}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_STDLIB:
                        raise BuildError(f"server/{name}.py imports {top}")
    return sorted(seen)


def make_index_html(source: str, notice: str) -> str:
    """client/index.html -> preview index.html (three insertions, each checked)."""
    for needle in (MAIN_SCRIPT_TAG, STYLES_LINK, CONTROLS_HINT_OPEN):
        if source.count(needle) != 1:
            raise BuildError(f"client/index.html: expected exactly one {needle!r}")
    html = source.replace(
        STYLES_LINK,
        STYLES_LINK + '\n    <link rel="stylesheet" href="./preview.css" />',
    )
    html = html.replace(
        CONTROLS_HINT_OPEN,
        CONTROLS_HINT_OPEN + f'\n          <span class="preview-touch-hint">{TOUCH_HINT}</span>',
    )
    html = html.replace(
        MAIN_SCRIPT_TAG,
        f'<div id="preview-standin" class="preview-standin" role="note">{notice}</div>\n\n'
        '    <!-- Web preview: install the in-browser server before the client starts -->\n'
        '    <script type="module" src="./src/preview_boot.js"></script>\n'
        f"    {MAIN_SCRIPT_TAG}",
    )
    html = re.sub(
        r"<title>(.*?)</title>",
        lambda m: f"<title>{m.group(1)} (web preview)</title>",
        html,
        count=1,
    )
    return html


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _client_files() -> list[Path]:
    out: list[Path] = []
    for p in sorted(CLIENT_DIR.rglob("*")):
        rel = p.relative_to(CLIENT_DIR)
        if any(part in CLIENT_SKIP_NAMES for part in rel.parts[:-1]):
            continue
        if not p.is_file():
            continue
        if rel.as_posix() == "index.html" or p.name in CLIENT_SKIP_NAMES or p.suffix == ".pyc":
            continue
        out.append(p)
    return out


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(out_dir: Path) -> dict[str, object]:
    out_dir = out_dir.resolve()
    if out_dir == REPO_ROOT or REPO_ROOT.is_relative_to(out_dir):
        raise BuildError(f"refusing to replace {out_dir}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    notice = standin_notice()

    # 1. Client, as is, and the preview index.html.
    for src in _client_files():
        _copy(src, out_dir / src.relative_to(CLIENT_DIR))
    index_src = (CLIENT_DIR / "index.html").read_text(encoding="utf-8")
    (out_dir / "index.html").write_text(make_index_html(index_src, notice), encoding="utf-8", newline="\n")
    for needed in ("src/preview_boot.js", "src/preview_worker.js", "src/local_socket.js", "preview.css"):
        if not (out_dir / needed).is_file():
            raise BuildError(f"client file missing: client/{needed}")

    # 2. Python side: the web entry's import closure and Boop's mesh.
    py_files: list[tuple[str, Path]] = [
        (f"server/{name}.py", SERVER_DIR / f"{name}.py") for name in server_closure()
    ]
    py_files += [(f"assets/boop/{name}", BOOP_DIR / name) for name in BOOP_FILES]
    manifest_files = []
    content_hash = hashlib.sha256()
    for rel, src in py_files:
        data = src.read_bytes()
        _copy(src, out_dir / "py" / rel)
        digest = _sha256(data)
        manifest_files.append({"path": rel, "size": len(data), "sha256": digest})
        content_hash.update(rel.encode() + b"\0" + digest.encode())
    for src in _client_files():
        content_hash.update(src.relative_to(CLIENT_DIR).as_posix().encode() + b"\0")
        content_hash.update(_sha256(src.read_bytes()).encode())
    build_id = f"web-preview-{content_hash.hexdigest()[:12]}"
    manifest = {"build": build_id, "files": manifest_files}
    (out_dir / "py" / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )

    # 3. GitHub Pages: no Jekyll processing.
    (out_dir / ".nojekyll").write_bytes(b"")

    # 4. Checks on the result.
    total = 0
    count = 0
    for p in out_dir.rglob("*"):
        if p.is_file():
            size = p.stat().st_size
            if size > MAX_FILE_BYTES:
                raise BuildError(f"{p.relative_to(out_dir)} is over 20 MB")
            total += size
            count += 1
    return {"out": out_dir, "files": count, "bytes": total, "build": build_id}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (replaced)")
    args = ap.parse_args(argv)
    try:
        info = build(args.out)
    except BuildError as exc:
        print(f"build_preview: error: {exc}", file=sys.stderr)
        return 1
    try:
        shown = Path(info["out"]).relative_to(REPO_ROOT).as_posix()  # type: ignore[arg-type]
    except ValueError:
        shown = str(info["out"])
    print(f"build_preview: {info['files']} files, {info['bytes'] / 1e6:.2f} MB -> {shown} ({info['build']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
