"""RunState — the TUI-owned model shared across screens.

Holds the chosen sources, the discovered candidate pool, the queue of ItemState
objects, and a one-time-cached registry of Template objects (loaded once at app
startup so Screen 3 and the production worker never re-glob renderer/templates/
per item). Pure data + a couple of helpers; imports no textual.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from scripts.pipeline.registry import Template
from scripts.pipeline.state import ItemState


def _default_sources() -> dict:
    return {"reddit_subs": [], "rss_feeds": False, "pasted_url": None}


@dataclass
class GroupSpec:
    """A themed roundup: a title and the candidate ids that belong to it."""
    title: str
    member_ids: list[str] = field(default_factory=list)


@dataclass
class RunState:
    sources: dict = field(default_factory=_default_sources)
    candidates: list[dict] = field(default_factory=list)
    queue: list[ItemState] = field(default_factory=list)
    templates: list[Template] = field(default_factory=list)
    # Cache for template rankings: (candidate_id, fmt, ratio) -> (rankings, rejected).
    # Avoids re-calling Claude when navigating back and re-entering setup with the
    # same selections.
    rank_cache: dict = field(default_factory=dict)
    # Group title suggested by AI clustering (used as carousel headline override)
    pending_group_title: str | None = None
    # Confirmed roundup groups; the batch runner renders each as ONE carousel.
    groups: list["GroupSpec"] = field(default_factory=list)

    def queue_from_candidates(self, indices: list[int]) -> None:
        """Build the queue from selected candidate-pool indices (in order).

        Out-of-range indices are ignored. Each selected candidate becomes a
        fresh ItemState in stage 'queued'.
        """
        self.queue = [
            ItemState(candidate=self.candidates[i])
            for i in indices
            if 0 <= i < len(self.candidates)
        ]

    def partition_queue(self) -> tuple[list[tuple["GroupSpec", list[ItemState]]], list[ItemState]]:
        """Split the queue into (grouped, solo).

        grouped: list of (GroupSpec, [ItemState, ...]) — only members that are
                 actually in the queue, in queue order.
        solo:    [ItemState, ...] — queue items not claimed by any group.

        A group with fewer than 2 present members degrades: its members fall
        back into solo (a 1-item roundup is just a solo render).
        """
        grouped_ids: set[str] = set()
        out_groups: list[tuple[GroupSpec, list]] = []
        for g in self.groups:
            member_set = set(g.member_ids)
            members = [it for it in self.queue
                       if it.candidate.get("id") in member_set]
            if len(members) >= 2:
                out_groups.append((g, members))
                grouped_ids.update(m.candidate.get("id") for m in members)
        solo = [it for it in self.queue
                if it.candidate.get("id") not in grouped_ids]
        return out_groups, solo
