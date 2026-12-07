#!/usr/bin/env python3
"""Check that ``third_party/nedo`` is the pinned upstream commit, unchanged.

    python scripts/verify_vendor.py            # vendored files against the manifest
    python scripts/verify_vendor.py --write    # make the manifest from the upstream clone

The manifest ``requirements/nedo-vendor.sha256`` holds the sha256 of every
upstream file at the pinned commit. It is written from a clone of upstream in
the cache folder (``upstream/nedo``), never from the vendored copy. When that
clone is present, the manifest is also checked against it.

A file changed on purpose must be listed in ``third_party/nedo/PATCHES.md``
and in ``PATCHED`` below with its new sha256. Exit code 0 means clean.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from physics.paths import cache_dir, nedo_root  # noqa: E402

COMMIT = "d8584335350e9171096d852378e55f47f60b82b8"
MANIFEST = ROOT / "requirements" / "nedo-vendor.sha256"
LEFT_OUT = {"assets/teaser.jpg"}            # see PATCHES.md
ADDED = {"PATCHES.md"}                      # ours, not upstream
PATCHED: dict = {                           # path -> sha256 of our version (see PATCHES.md)
    "nedo/collision/hash.py": "40b59851a507b4e097a9f7013c52e7f15002db957381e1bad0c17086fe6123d6",
    "nedo/collision/hash_kernels.py": "9bf3a0e20740a173a04cb3d30fb001ae48affe343149a29214d7757fe1da651b",
    "nedo/nn/fused.py": "199e1392a0e9deb013d97c1a10ebc356575fcbe2cb44ab9d5576464ceef2d976",
    "nedo/nn/network.py": "98855c3137942fb03914f0ff87dba2c83af8836c026109c3471170ab35b97109",
    "nedo/solver/graph.py": "2a9703d28efbbe95d63ab309268d7e88f28dca840270ed3057425531300082ba",
    "nedo/solver/solver.py": "626081bdfebbe893a877c914fcc1c747e602367249507428a65cff0ebb066709",
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clone_dir() -> Path:
    return cache_dir() / "upstream" / "nedo"


def upstream_hashes(clone: Path) -> dict:
    """sha256 of every file of the pinned commit, read from the clone's objects."""
    def git(*args) -> bytes:
        return subprocess.run(["git", "-C", str(clone), *args], capture_output=True, check=True).stdout

    names = git("ls-tree", "-r", "--name-only", "-z", COMMIT).decode().split("\0")
    return {name: sha256(git("show", f"{COMMIT}:{name}")) for name in names if name}


def read_manifest() -> dict:
    entries = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            digest, name = line.split("  ", 1)
            entries[name] = digest
    return entries


def vendored_hashes() -> dict:
    root = nedo_root()
    return {path.relative_to(root).as_posix(): sha256(path.read_bytes())
            for path in sorted(root.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts}


def check(manifest: dict, vendored: dict) -> list:
    problems = []
    if (nedo_root() / ".git").exists():
        problems.append("nested .git folder")
    for name, digest in sorted(manifest.items()):
        if name in LEFT_OUT:
            if name in vendored:
                problems.append(f"should be left out: {name}")
        elif name not in vendored:
            problems.append(f"missing: {name}")
        elif vendored[name] != PATCHED.get(name, digest):
            problems.append(f"changed: {name}")
    for name in sorted(set(vendored) - set(manifest) - ADDED):
        problems.append(f"not in upstream: {name}")
    for name in sorted(set(PATCHED) - set(manifest)):
        problems.append(f"patched file is not in upstream: {name}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true", help="write the manifest from the upstream clone")
    args = parser.parse_args(argv)
    clone = clone_dir()
    has_clone = (clone / ".git").exists()

    if args.write:
        if not has_clone:
            print("no upstream clone in the cache folder (upstream/nedo)")
            return 1
        hashes = upstream_hashes(clone)
        lines = [f"# sha256 of github.com/zhojyu/nedo at {COMMIT}", "# written by scripts/verify_vendor.py --write"]
        lines += [f"{digest}  {name}" for name, digest in sorted(hashes.items())]
        MANIFEST.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {MANIFEST.relative_to(ROOT).as_posix()}: {len(hashes)} files")

    manifest = read_manifest()
    problems = check(manifest, vendored_hashes())
    if has_clone and upstream_hashes(clone) != manifest:
        problems.append("the manifest differs from the upstream clone")
    for line in problems:
        print(line)
    print(f"{len(manifest)} upstream files, {len(LEFT_OUT)} left out, {len(PATCHED)} patched, "
          f"upstream clone {'checked' if has_clone else 'not present'}: "
          f"{'clean' if not problems else f'{len(problems)} problems'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
