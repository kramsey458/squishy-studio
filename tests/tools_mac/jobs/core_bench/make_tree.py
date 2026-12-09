"""python make_tree.py SRC DEST: a source tree for core_bench.cjs.

Copies the page's Python files (scripts/build_preview.py server_closure), Boop's asset, the economy
player (tests/server/economy_sim.py) and client/src/softcore.wasm (when it exists) from the project at SRC into DEST, and
writes DEST/files.json (the list that bench_worker.js loads into Pyodide).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path


def main() -> int:
    src, dst = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    spec = importlib.util.spec_from_file_location("bp", src / "scripts" / "build_preview.py")
    bp = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bp)
    files = [f"server/{m}.py" for m in bp.server_closure()]
    files += ["assets/boop/boop.npz", "assets/boop/boop.json", "tests/server/economy_sim.py"]
    shutil.rmtree(dst, ignore_errors=True)
    for f in files:
        (dst / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / f, dst / f)
    wasm = src / "client" / "src" / "softcore.wasm"
    if wasm.exists():  # a tree from before the core (main) has none: it runs the NumPy path only
        shutil.copy2(wasm, dst / "softcore.wasm")
    (dst / "files.json").write_text(json.dumps(files), encoding="utf-8")
    print(len(files), "files ->", dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
