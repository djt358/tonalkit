"""The order of the page: the groups in `scorer.GROUPS` order (the scorer hearing the twin card's
reading first, then its other disagreements, the clips it is unsure of, those it never graded and
those it agrees with); within a group the most doubtful first, then corpus order. DJ listens to
every clip; the order decides which he hears while he is fresh. A clip a second rater heard
otherwise (R138) comes first of all."""

from __future__ import annotations

from collections.abc import Collection, Sequence

from .scorer import GROUPS, ScorerView


def review_order(ids: Sequence[str], views: dict[str, ScorerView], flagged: Collection[str] = ()) -> list[str]:
    """`ids` (in corpus order) in page order; clips a second rater heard otherwise (`flagged`,
    R138) come before everything else."""
    position = {cid: i for i, cid in enumerate(ids)}

    def key(cid: str) -> tuple[bool, int, float, int]:
        view = views[cid]
        doubt = -(view.doubt if view.doubt is not None else 0.0)
        return cid not in flagged, GROUPS.index(view.group), doubt, position[cid]

    return sorted(ids, key=key)
