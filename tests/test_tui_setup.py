from __future__ import annotations

from scripts.tui.screens.setup import ranked_label, rejected_label


def test_ranked_label_formats_score_and_reason():
    r = {"template": "carousel-cover", "score": 4.0, "reason": "punchy headline"}
    assert ranked_label(r) == "carousel-cover  (4.0)  — punchy headline"


def test_ranked_label_missing_reason():
    r = {"template": "diy-style", "score": 5.0}
    assert ranked_label(r) == "diy-style  (5.0)"


def test_rejected_label_greys_with_reason():
    assert rejected_label("news-reel", "needs video, you chose carousel") == (
        "[red]✗ news-reel — needs video, you chose carousel[/red]"
    )
