"""Shared set-up of the server tests."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterator

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from server import room_build  # noqa: E402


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
