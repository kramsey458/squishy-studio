"""Mac lab runner: verifies Paper 17 Phong skin & Paper 15 audio on real Metal GPU."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    Path("out").mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        ["node", "tests/e2e/verify_phong_skin_mac.cjs", "out", sys.executable],
        check=False,
    )
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
