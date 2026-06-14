from __future__ import annotations

from scripts.tui.screens.start import assemble_sources


def test_assemble_sources_reddit_only():
    out = assemble_sources(
        reddit_subs=["r/LocalLLaMA", "r/singularity"],
        rss_enabled=False,
        pasted_url="",
    )
    assert out == {
        "reddit_subs": ["r/LocalLLaMA", "r/singularity"],
        "rss_feeds": False,
        "pasted_url": None,
        "pasted_urls": [],
    }


def test_assemble_sources_url_trimmed_and_rss_on():
    out = assemble_sources(
        reddit_subs=[],
        rss_enabled=True,
        pasted_url="  https://x.com/a/b  ",
    )
    assert out == {
        "reddit_subs": [],
        "rss_feeds": True,
        "pasted_url": "https://x.com/a/b",
        "pasted_urls": [],
    }


def test_assemble_sources_blank_url_is_none():
    out = assemble_sources(reddit_subs=[], rss_enabled=False, pasted_url="   ")
    assert out["pasted_url"] is None


def test_assemble_sources_multi_urls():
    out = assemble_sources(
        reddit_subs=[],
        rss_enabled=False,
        pasted_url="",
        pasted_urls=["https://reddit.com/r/x/1", "  https://news.com/a  ", ""],
    )
    assert out["pasted_urls"] == ["https://reddit.com/r/x/1", "https://news.com/a"]
    assert out["pasted_url"] is None
