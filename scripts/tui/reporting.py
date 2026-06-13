"""make_report — bind a Report callback to a single ItemState.

The engine calls report(stage, message, pct) on every stage start/step/finish.
This factory's callback mutates the bound ItemState and stamps last_update with
a monotonic timestamp — that timestamp is the sole stall-detection key (§5.3).
The `clock` arg is injectable purely for deterministic tests.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from scripts.pipeline import Report
from scripts.pipeline.state import ItemState


def make_report(
    item: ItemState,
    clock: Callable[[], float] = time.monotonic,
) -> Report:
    def report(stage: str, message: str, pct: Optional[float] = None) -> None:
        item.stage = stage
        item.message = message
        item.pct = pct
        item.last_update = clock()

    return report
