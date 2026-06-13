"""Autopilot pipeline package — engine, sources, ranking, registry, state.

Defines the single engine<->UI communication contract: the Report callback.
"""
from __future__ import annotations

from typing import Callable, Optional

# The one and only communication contract between engine and UI.
# stage:   short machine token — one of:
#          "discover" | "rank" | "enrich" | "produce" | "done" | "error"
# message: human-readable detail line (also the forwarded subprocess stdout line)
# pct:     0.0-1.0 fractional progress, or None for indeterminate/black-box stages
Report = Callable[[str, str, Optional[float]], None]

__all__ = ["Report"]
