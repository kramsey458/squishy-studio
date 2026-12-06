"""Squishy Studio physics: thin, tested layers over the vendored NeDO solver.

Importing this package makes the vendored solver importable as ``nedo``
(``third_party/nedo`` is put on ``sys.path`` when it is not there already).
"""
import sys

from .paths import nedo_root

_NEDO = str(nedo_root())
if _NEDO not in sys.path:
    sys.path.insert(0, _NEDO)

# Warp prints one line per kernel module it loads. Keep logs short unless asked.
import os as _os

if not _os.environ.get("SQUISHY_WARP_VERBOSE"):
    try:
        import warp as _wp

        _wp.config.quiet = True
    except ImportError:  # mesh-only use without the solver environment
        pass
