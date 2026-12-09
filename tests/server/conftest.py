"""Shared set-up of the server tests.

The tests run on the body that the player gets: Body 2 (server/body2.py), in the room and on the
Range. ``BOOP_BODY=1`` runs them on Body 1, the fallback behind the switch: a test marked
``body2_fit`` holds a number fitted to Body 2 and is skipped in that run. The Body 1 run:

    BOOP_BODY=1 python -m pytest -q -m "not body2_fit" tests/server/test_body2.py \
        tests/server/test_room_build.py tests/server/test_range.py tests/server/test_range_flight.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterator

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from server import room_build  # noqa: E402
from server import toy_backend as _toy_backend  # noqa: E402

BODY1_RUN = os.environ.get("BOOP_BODY", "") == "1"
if BODY1_RUN:
    _init_body2 = _toy_backend.ToyBackend.__init__

    def _init_body1(self: object, *a: object, **k: object) -> None:
        k.setdefault("body2", False)
        _init_body2(self, *a, **k)  # type: ignore[arg-type]

    _toy_backend.ToyBackend.__init__ = _init_body1  # type: ignore[method-assign]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "body2_fit: holds a number fitted to Body 2 (skipped with BOOP_BODY=1)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not BODY1_RUN:
        return
    skip = pytest.mark.skip(reason="a number fitted to Body 2 (BOOP_BODY=1 runs Body 1)")
    for item in items:
        if "body2_fit" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _piece_kinds_stay_clean() -> Iterator[None]:
    """The piece kinds are module state: a test that turns the Range on registers its kinds
    (server/range_pieces.py). Each test starts with the kinds it found, so the room builder's
    tests see the room's kinds only, whatever ran before them."""
    kinds = {k: dict(v) for k, v in room_build.KINDS.items()}
    ids = dict(room_build.KIND_IDS)
    yield
    room_build.KINDS.clear()
    room_build.KINDS.update(kinds)
    room_build.KIND_IDS.clear()
    room_build.KIND_IDS.update(ids)
