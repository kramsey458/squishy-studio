"""The Range's wallet: the one money of the game (docs/RANGE.md section 7, docs/MVP.md).

The play room pays nothing (the owner, 2026-12-07: "Range carries all pay and
progress"). So the money lives here, next to the Range, and not in ``ServerCore``:

- ``settle(record)`` pays one finished run (``server/range_progress.py`` run_pay)
  and keeps the clears;
- ``buy(key)`` sells the next tier of a kit category (and wears it);
- ``equip(key, level)`` wears an owned tier (the shop);
- ``to_json`` / ``restore`` carry the wallet in the browser's storage between
  sessions (the client sends the blob back with ``range_restore``);
- ``payload`` is ``SCENE.range.wallet`` (docs/PROTOCOL.md section 10).

The client shows the money with ``client/src/range_money.js`` (the pill, the
motes, the side log). Pure module: no I/O, no clock, no randomness.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from . import range_progress as rp

WALLET_FORMAT = "squishy-range-wallet"  # the same name as client/src/range_money.js
WALLET_VERSION = 1
MAX_WALLET_CENTS = 10**12  # client/src/range_money.js MAX_WALLET_CENTS


def _cents(v: Any) -> int:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
        return 0
    return int(max(0, min(MAX_WALLET_CENTS, round(float(v)))))


class RangeWallet:
    """Money in whole cents and the player's Range progress (kit levels, clears, runs)."""

    def __init__(self) -> None:
        self.cents = 0
        self.earned_cents = 0
        self.spent_cents = 0
        self.progress = rp.RangeProgress()
        self.last: dict[str, Any] | None = None  # the pay lines of the last run (the run card)
        self.restored = False

    # -- the kit ----------------------------------------------------------

    def boosts(self) -> dict[str, float]:
        """The kit in real units (server/range_world.py ``set_kit``)."""
        return self.progress.boosts()

    @property
    def walls(self) -> int:
        return self.progress.walls

    # -- pay and buy ------------------------------------------------------

    def settle(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Pay one finished run. Returns the card's pay block (also kept as ``last``)."""
        walls_before = self.progress.walls
        pay = self.progress.settle(record)
        cents = _cents(max(0.0, pay.total) * 100.0)
        self._credit(cents)
        self.last = {
            "run": self.progress.runs,
            "lines": [
                # value: the share of the goal (test pay) or the measure that paid (the side log's word)
                {"kind": x.kind, "key": x.key, "text": x.text, "cents": int(round(x.dollars * 100)), "value": round(float(x.value), 4)}
                for x in pay.lines
            ],
            "total_cents": cents,
            "walls_before": walls_before,
            "money_cents": self.cents,
        }
        return self.last

    def _credit(self, cents: int) -> None:
        self.cents = min(MAX_WALLET_CENTS, self.cents + max(0, int(cents)))
        self.earned_cents = min(MAX_WALLET_CENTS, self.earned_cents + max(0, int(cents)))

    def buy(self, key: Any) -> tuple[bool, str | None, dict[str, Any]]:
        """Buy the next tier of a kit category, or one more of a toy (its Toys shelf): open, below
        its top, and enough money."""
        if not isinstance(key, str) or not self.progress.can_buy(key):
            return False, "range", {}
        lv = self.progress.level(key)
        price = self.progress.price_of(key)
        if price is None:
            return False, "range", {}
        cents = int(round(price * 100))
        if cents > self.cents:
            return False, "funds", {"range": key, "level": lv, "price": price, "money_cents": self.cents}
        self.cents -= cents
        self.spent_cents = min(MAX_WALLET_CENTS, self.spent_cents + cents)
        self.progress.buy(key)
        return True, None, {"range": key, "level": lv + 1, "price": price, "money_cents": self.cents}

    def equip(self, key: Any, level: Any) -> tuple[bool, str | None, dict[str, Any]]:
        """Wear an owned tier of a kit category (gear: 0 takes it off). No money moves."""
        if not self.progress.can_wear(key, level):
            return False, "range", {}
        self.progress.wear(key, level)
        return True, None, {"range": key, "worn": self.progress.worn_level(key), "level": self.progress.level(key)}

    # -- save -------------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        return {
            "format": WALLET_FORMAT,
            "version": WALLET_VERSION,
            "cents": int(self.cents),
            "earned_cents": int(self.earned_cents),
            "spent_cents": int(self.spent_cents),
            "progress": self.progress.to_json(),
        }

    def restore(self, blob: Any) -> bool:
        """Load a saved wallet once per server session. A broken blob changes nothing.

        Nothing bought or cleared is lost: the kit levels and the clears are the larger
        of the two, and the money is the saved money plus what this session earned
        before the restore (a fresh server has earned nothing).
        """
        if self.restored or not isinstance(blob, dict) or blob.get("format") != WALLET_FORMAT:
            return False
        ver = blob.get("version")
        if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            return False
        saved = rp.RangeProgress.from_json(blob.get("progress"))
        self.progress = rp.RangeProgress.merge(saved, self.progress)
        # The money: what the save held plus this session's net (a fresh session: 0)
        net = self.cents
        self.cents = min(MAX_WALLET_CENTS, _cents(blob.get("cents")) + net)
        self.earned_cents = min(MAX_WALLET_CENTS, _cents(blob.get("earned_cents")) + self.earned_cents)
        self.spent_cents = min(MAX_WALLET_CENTS, _cents(blob.get("spent_cents")) + self.spent_cents)
        self.restored = True
        return True

    def reset(self) -> None:
        """A new wallet (a test, or the player's own reset of the Range)."""
        self.__init__()

    # -- wire -------------------------------------------------------------

    def payload(self) -> dict[str, Any]:
        """``SCENE.range.wallet`` (docs/PROTOCOL.md section 10.5)."""
        return {
            "currency": "$",
            "money_cents": int(self.cents),
            "earned_cents": int(self.earned_cents),
            **self.progress.payload(self.cents / 100.0),
            "last": self.last,
            "restored": self.restored,
            "save": self.to_json(),
        }
