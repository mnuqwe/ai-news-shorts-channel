from __future__ import annotations

import hashlib

from scripts.pipeline.sources import (
    _parse_count,
    dedup_key,
    engagement_key,
    fallback_id,
)


# --- _parse_count ---------------------------------------------------------

def test_parse_count_lowercase_k():
    assert _parse_count("1.2k") == 1200


def test_parse_count_uppercase_k():
    assert _parse_count("15K") == 15000


def test_parse_count_millions():
    assert _parse_count("2.3m") == 2300000


def test_parse_count_empty_string():
    assert _parse_count("") == 0


def test_parse_count_garbage_returns_zero():
    assert _parse_count("garbage") == 0


def test_parse_count_none_returns_zero():
    assert _parse_count(None) == 0


def test_parse_count_int_passthrough():
    assert _parse_count(321) == 321


def test_parse_count_comma_separated():
    assert _parse_count("1,234") == 1234


# --- dedup_key ------------------------------------------------------------

def test_dedup_key_prefers_url():
    assert dedup_key({"url": "u1", "id": "i1"}) == "u1"


def test_dedup_key_falls_back_to_id():
    assert dedup_key({"id": "i1"}) == "i1"


def test_dedup_key_empty_when_neither():
    assert dedup_key({}) == ""


def test_engagement_key_uses_score_then_comments():
    assert engagement_key({"score": 50, "num_comments": 7}) == (50, 7)


def test_engagement_key_coerces_none_to_zero():
    # The RSS jsonl rows carry score: null — must not blow up.
    assert engagement_key({"score": None, "num_comments": None}) == (0, 0)


def test_engagement_key_missing_keys_default_zero():
    assert engagement_key({}) == (0, 0)


def test_engagement_key_coerces_string_score_from_scrape_path():
    # The reddit SCRAPE path hands the normalizer a STRING score; if any
    # candidate ever reaches engagement_key un-normalized, _parse_count must
    # protect the sort from a str-vs-int comparison crash (issue major #4).
    assert engagement_key({"score": "50", "num_comments": "7"}) == (50, 7)


def test_engagement_key_handles_abbreviated_score():
    # Abbreviated scores like "1.2k" must not raise — _parse_count handles them.
    assert engagement_key({"score": "1.2k", "num_comments": "0"}) == (1200, 0)


def test_engagement_key_garbage_score_returns_zero_tuple():
    # A completely unparseable score must not crash the sort — returns (0, 0).
    assert engagement_key({"score": "??", "num_comments": "!!"}) == (0, 0)


def test_fallback_id_is_sha1_first_12():
    url = "https://example.com/a"
    expected = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    assert fallback_id(url) == expected
    assert len(fallback_id(url)) == 12


import json  # noqa: E402

from scripts.pipeline.sources import (  # noqa: E402
    _newest_jsonl,
    _normalize_rss_row,
    read_rss,
)


def _capturing_report():
    calls = []

    def report(stage, message, pct=None):
        calls.append((stage, message, pct))

    return report, calls


def test_normalize_rss_row_maps_jsonl_keys():
    row = {
        "id": "abc123",
        "source": "x",
        "source_handle": "@AnthropicAI",
        "url": "https://x.com/AnthropicAI/status/1",
        "title": "Big AI news",
        "body": "Some body text here",
        "author": "Anthropic",
        "posted_at": "2026-06-05T19:27:21+00:00",
        "score": 42,
        "raw_payload": None,
        "tags": ["ai"],
    }
    c = _normalize_rss_row(row)
    assert c["id"] == "abc123"
    assert c["source"] == "rss"
    assert c["source_handle"] == "@AnthropicAI"
    assert c["url"] == "https://x.com/AnthropicAI/status/1"
    assert c["title"] == "Big AI news"
    assert c["body"] == "Some body text here"
    assert c["author"] == "Anthropic"
    assert c["posted_at"] == "2026-06-05T19:27:21+00:00"
    assert c["score"] == 42
    assert c["num_comments"] == 0
    assert c["media_type"] == "none"
    assert c["media_url"] is None
    assert c["has_screenshot"] is False
    assert c["tags"] == ["ai"]
    assert c["raw"] == row
    # text_length bucketed from title + body
    assert c["text_length"] in ("short", "medium", "long")


def test_normalize_rss_row_score_null_becomes_zero():
    # The real data/raw jsonl rows carry "score": null.
    row = {"id": "x", "url": "u", "title": "t", "body": "", "score": None}
    c = _normalize_rss_row(row)
    assert c["score"] == 0


def test_normalize_rss_row_missing_keys_have_defaults():
    c = _normalize_rss_row({"id": "x", "url": "u"})
    assert c["title"] == ""
    assert c["body"] == ""
    assert c["author"] == ""
    assert c["posted_at"] == ""
    assert c["score"] == 0
    assert c["tags"] == []


def test_newest_jsonl_picks_lexicographically_last(tmp_path):
    (tmp_path / "2026-06-01.jsonl").write_text("{}\n")
    (tmp_path / "2026-06-06.jsonl").write_text("{}\n")
    (tmp_path / "2026-06-03.jsonl").write_text("{}\n")
    newest = _newest_jsonl(tmp_path)
    assert newest is not None
    assert newest.name == "2026-06-06.jsonl"


def test_newest_jsonl_none_when_empty(tmp_path):
    assert _newest_jsonl(tmp_path) is None


def test_newest_jsonl_none_when_dir_missing(tmp_path):
    assert _newest_jsonl(tmp_path / "does-not-exist") is None


def test_read_rss_reads_newest_file(tmp_path, monkeypatch):
    import scripts.pipeline.sources as sources_mod

    old = {"id": "old1", "url": "uold", "title": "old", "body": "", "score": 1}
    new1 = {"id": "n1", "url": "un1", "title": "new one", "body": "", "score": 9}
    new2 = {"id": "n2", "url": "un2", "title": "new two", "body": "", "score": 5}
    (tmp_path / "2026-06-01.jsonl").write_text(json.dumps(old) + "\n")
    (tmp_path / "2026-06-06.jsonl").write_text(
        json.dumps(new1) + "\n" + json.dumps(new2) + "\n"
    )
    monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)

    report, calls = _capturing_report()
    out = read_rss(report)

    ids = {c["id"] for c in out}
    assert ids == {"n1", "n2"}              # only the newest file, not old1
    assert all(c["source"] == "rss" for c in out)
    assert any(s == "discover" for s, _, _ in calls)


def test_read_rss_skips_blank_and_malformed_lines(tmp_path, monkeypatch):
    import scripts.pipeline.sources as sources_mod

    good = {"id": "g", "url": "ug", "title": "ok", "body": "", "score": 0}
    content = "\n".join([json.dumps(good), "", "{ not json", "   "]) + "\n"
    (tmp_path / "2026-06-06.jsonl").write_text(content)
    monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)

    report, _ = _capturing_report()
    out = read_rss(report)
    assert [c["id"] for c in out] == ["g"]   # malformed/blank lines skipped


def test_read_rss_empty_when_no_files(tmp_path, monkeypatch):
    import scripts.pipeline.sources as sources_mod

    monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)
    report, _ = _capturing_report()
    assert read_rss(report) == []


from scripts.pipeline.sources import (  # noqa: E402
    _normalize_reddit_post,
    _normalize_url_fetch,
    read_url,
)


def test_normalize_reddit_video_post():
    # SCRAPE-path shape: post-title/subreddit + STRING score (as read_reddit builds it).
    attrs = {
        "post-title": "Cool demo",
        "subreddit": "LocalLLaMA",
        "author": "someone",
        "score": "321",
        "num_comments": "44",
        "is_video": True,
        "media_url": None,
        "gallery_urls": [],
        "permalink": "/r/LocalLLaMA/comments/abc/cool/",
    }
    c = _normalize_reddit_post(attrs)
    assert c["source"] == "reddit"
    assert c["source_handle"] == "r/LocalLLaMA"
    assert c["title"] == "Cool demo"
    assert c["score"] == 321              # string coerced to int
    assert c["num_comments"] == 44
    assert c["media_type"] == "video"
    assert c["url"] == "https://www.reddit.com/r/LocalLLaMA/comments/abc/cool/"
    assert c["raw"] == attrs


def test_normalize_reddit_image_post():
    attrs = {
        "post-title": "A picture",
        "subreddit": "art",
        "score": "10",
        "media_url": "https://i.redd.it/x.jpg",
        "permalink": "/r/art/comments/p/",
    }
    c = _normalize_reddit_post(attrs)
    assert c["media_type"] == "image"
    assert c["media_url"] == "https://i.redd.it/x.jpg"


def test_normalize_reddit_gallery_is_image():
    attrs = {
        "post-title": "gallery",
        "subreddit": "pics",
        "gallery_urls": ["https://i.redd.it/a.jpg", "https://i.redd.it/b.jpg"],
        "permalink": "/r/pics/comments/g/",
    }
    c = _normalize_reddit_post(attrs)
    assert c["media_type"] == "image"


def test_normalize_reddit_text_post_is_none():
    attrs = {
        "post-title": "just text",
        "subreddit": "AskReddit",
        "permalink": "/r/AskReddit/comments/t/",
    }
    c = _normalize_reddit_post(attrs)
    assert c["media_type"] == "none"
    assert c["media_url"] is None
    assert c["has_screenshot"] is False


def test_normalize_reddit_abbreviated_score_coerced_to_int():
    # Real scraped shreddit-post attrs carry abbreviated scores like "1.2k".
    # _normalize_reddit_post must coerce these to int without raising ValueError.
    attrs = {
        "post-title": "Viral AI post",
        "subreddit": "LocalLLaMA",
        "author": "someone",
        "score": "1.2k",
        "num_comments": "305",
        "is_video": False,
        "media_url": None,
        "gallery_urls": [],
        "permalink": "/r/LocalLLaMA/comments/xyz/viral/",
    }
    c = _normalize_reddit_post(attrs)
    assert c["score"] == 1200    # "1.2k" -> 1200 (int)
    assert c["num_comments"] == 305


def test_normalize_url_fetch_pops_screenshot_bytes_and_sets_id():
    # FETCH-dict shape: title/selftext + INT score (as fetch_post_playwright returns).
    fetch = {
        "title": "Tweet headline",
        "selftext": "the body",
        "author": "user",
        "subreddit": "",
        "score": 0,
        "num_comments": 0,
        "is_video": False,
        "is_gallery": False,
        "media_url": "",
        "gallery_urls": [],
        "permalink": "/r/x/comments/y/",
        "_screenshot_bytes": b"PNGDATA",
    }
    url = "https://x.com/foo/status/1"
    c = _normalize_url_fetch(fetch, url)
    from scripts.pipeline.sources import fallback_id

    assert c["id"] == fallback_id(url)
    assert c["source"] == "url"
    assert c["source_handle"] == "url"
    assert c["url"] == url
    assert c["title"] == "Tweet headline"
    assert c["body"] == "the body"
    assert c["has_screenshot"] is True
    # screenshot bytes must be popped from the raw passthrough (not JSON-serializable)
    assert "_screenshot_bytes" not in c["raw"]


def test_normalize_url_fetch_text_post_media_url_empty_string_to_none():
    # fetch dict media_url is "" for text posts -> normalize to None.
    fetch = {
        "title": "t",
        "selftext": "",
        "is_video": False,
        "is_gallery": False,
        "media_url": "",
        "gallery_urls": [],
        "score": 3,
        "num_comments": 1,
    }
    c = _normalize_url_fetch(fetch, "https://example.com/p")
    assert c["media_type"] == "none"
    assert c["media_url"] is None
    assert c["score"] == 3


def test_read_url_returns_single_candidate(monkeypatch):
    import scripts.pipeline.sources as sources_mod

    fake_fetch = {
        "title": "T",
        "selftext": "B",
        "author": "a",
        "subreddit": "",
        "score": 7,
        "num_comments": 2,
        "is_video": False,
        "is_gallery": False,
        "media_url": "",
        "gallery_urls": [],
        "permalink": "",
        "_screenshot_bytes": None,
    }
    monkeypatch.setattr(
        sources_mod, "fetch_post_playwright", lambda u: dict(fake_fetch)
    )
    report, calls = _capturing_report()
    out = read_url("https://example.com/post", report)
    assert len(out) == 1
    assert out[0]["source"] == "url"
    assert out[0]["score"] == 7


def test_read_url_empty_on_failed_fetch(monkeypatch):
    import scripts.pipeline.sources as sources_mod

    monkeypatch.setattr(sources_mod, "fetch_post_playwright", lambda u: {})
    report, _ = _capturing_report()
    assert read_url("https://example.com/post", report) == []


import threading  # noqa: E402

from scripts.pipeline.sources import (  # noqa: E402
    HEARTBEAT_INTERVAL_SECONDS,
    _heartbeat,
)


def test_heartbeat_interval_is_about_two_seconds():
    assert HEARTBEAT_INTERVAL_SECONDS == 2.0


def test_heartbeat_emits_until_stopped(monkeypatch):
    # Drive the loop without real sleeping: each Event.wait() call records the
    # requested timeout and returns False twice (loop continues) then True (stop).
    waits = []
    returns = iter([False, False, True])

    class FakeEvent:
        def wait(self, timeout=None):
            waits.append(timeout)
            return next(returns)

    report, calls = _capturing_report()
    _heartbeat(report, FakeEvent(), "scanning r/LocalLLaMA…")

    # Two heartbeats emitted (the two False returns); the True return stops it.
    assert len(calls) == 2
    assert all(stage == "discover" for stage, _, _ in calls)
    assert all(pct is None for _, _, pct in calls)
    assert all(msg == "scanning r/LocalLLaMA…" for _, msg, _ in calls)
    # Each wait used the ~2s interval.
    assert waits == [2.0, 2.0, 2.0]


def test_heartbeat_stops_immediately_when_already_set():
    ev = threading.Event()
    ev.set()
    report, calls = _capturing_report()
    _heartbeat(report, ev, "x")
    assert calls == []   # first wait() returns True -> no heartbeat emitted


from scripts.pipeline.sources import (  # noqa: E402
    _merge_dedup_sort,
    discover,
)


def test_merge_dedup_sort_sorts_descending_by_score():
    pool = _merge_dedup_sort(
        [
            {"url": "a", "score": 5, "num_comments": 0},
            {"url": "b", "score": 50, "num_comments": 0},
            {"url": "c", "score": 20, "num_comments": 0},
        ]
    )
    assert [c["url"] for c in pool] == ["b", "c", "a"]


def test_merge_dedup_sort_tiebreaks_on_num_comments():
    pool = _merge_dedup_sort(
        [
            {"url": "a", "score": 10, "num_comments": 2},
            {"url": "b", "score": 10, "num_comments": 99},
        ]
    )
    assert [c["url"] for c in pool] == ["b", "a"]


def test_merge_dedup_collapses_on_url_keeping_higher_engagement():
    pool = _merge_dedup_sort(
        [
            {"url": "dup", "score": 5, "num_comments": 1},
            {"url": "dup", "score": 80, "num_comments": 0},  # higher score wins
            {"url": "other", "score": 1, "num_comments": 0},
        ]
    )
    urls = [c["url"] for c in pool]
    assert urls.count("dup") == 1
    dup = next(c for c in pool if c["url"] == "dup")
    assert dup["score"] == 80


def test_merge_dedup_uses_id_when_no_url():
    pool = _merge_dedup_sort(
        [
            {"id": "i1", "score": 3, "num_comments": 0},
            {"id": "i1", "score": 9, "num_comments": 0},
        ]
    )
    assert len(pool) == 1
    assert pool[0]["score"] == 9


def test_merge_dedup_empty_keys_are_never_merged():
    # Two candidates with neither url nor id must both survive.
    pool = _merge_dedup_sort(
        [
            {"title": "x", "score": 1, "num_comments": 0},
            {"title": "y", "score": 2, "num_comments": 0},
        ]
    )
    assert len(pool) == 2


def test_merge_dedup_collapses_same_story_across_sources():
    # Same discovery covered by 3 different outlets (different URLs) collapses to
    # one, keeping the highest-engagement version.
    pool = _merge_dedup_sort(
        [
            {"url": "a", "title": "Scientists build synthetic cell that grows, divides and passes DNA to offspring", "score": 500, "num_comments": 100},
            {"url": "b", "title": "For the First Time, a Cell Built From Scratch Grows and Divides | Quanta Magazine", "score": 900, "num_comments": 80},
            {"url": "c", "title": "This Cell Feeds, Grows and Reproduces. And It's Manmade. Scientists have long dreamed of this.", "score": 120, "num_comments": 10},
        ]
    )
    assert len(pool) == 1
    assert pool[0]["url"] == "b"          # highest score kept
    assert pool[0]["score"] == 900


def test_merge_dedup_keeps_distinct_stories_sharing_a_company():
    # Different stories that merely share a stopword'd company name must survive.
    pool = _merge_dedup_sort(
        [
            {"url": "1", "title": "OpenAI previews GPT-5.6 Sol model", "score": 100},
            {"url": "2", "title": "OpenAI model disproves 80-year-old math conjecture", "score": 90},
            {"url": "3", "title": "OpenAI builds custom AI chip with Broadcom", "score": 80},
            {"url": "4", "title": "OpenAI helps diagnose rare diseases at Boston Children's", "score": 70},
        ]
    )
    assert len(pool) == 4


def test_discover_fans_out_merges_dedups_sorts(monkeypatch):
    import scripts.pipeline.sources as sources_mod

    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: False)
    monkeypatch.setattr(
        sources_mod,
        "read_reddit",
        lambda subs, report, limit=None: [
            {"url": "r1", "score": 100, "num_comments": 0, "source": "reddit"},
            {"url": "shared", "score": 10, "num_comments": 0, "source": "reddit"},
        ],
    )
    monkeypatch.setattr(
        sources_mod,
        "read_rss",
        lambda report: [
            {"url": "rss1", "score": 50, "num_comments": 0, "source": "rss"},
            {"url": "shared", "score": 70, "num_comments": 0, "source": "rss"},
        ],
    )
    monkeypatch.setattr(
        sources_mod,
        "read_url",
        lambda url, report: [
            {"url": "u1", "score": 5, "num_comments": 0, "source": "url"}
        ],
    )

    report, calls = _capturing_report()
    pool = discover(
        {
            "reddit_subs": ["r/LocalLLaMA"],
            "rss_feeds": True,
            "pasted_url": "https://example.com/x",
        },
        report,
    )

    urls = [c["url"] for c in pool]
    # shared collapsed once, sorted by score desc: r1(100) shared(70) rss1(50) u1(5)
    assert urls == ["r1", "shared", "rss1", "u1"]
    shared = next(c for c in pool if c["url"] == "shared")
    assert shared["score"] == 70  # higher-engagement copy kept (rss)
    # final summary report
    assert calls[-1][0] == "discover"
    assert calls[-1][2] == 1.0
    assert "found 4 candidates" in calls[-1][1]


def test_read_reddit_limit_caps_per_sub_posts(monkeypatch):
    """When limit=2, read_reddit must keep at most 2 posts per subreddit even
    if the scraper returns more."""
    import scripts.pipeline.sources as sources_mod

    # Fake scrape returns 5 posts for any subreddit
    def fake_scrape(name, report):
        return [
            {"url": f"https://reddit.com/r/{name}/{i}", "score": i, "num_comments": 0}
            for i in range(5)
        ]

    monkeypatch.setattr(sources_mod, "_scrape_subreddit", fake_scrape)
    monkeypatch.setattr(sources_mod, "time", type("T", (), {"sleep": staticmethod(lambda _: None)})())

    report, _ = _capturing_report()
    out = sources_mod.read_reddit(["LocalLLaMA", "MachineLearning"], report, limit=2)

    # 2 subs × 2 posts each = 4 total
    assert len(out) == 4


def test_read_reddit_no_limit_returns_all_posts(monkeypatch):
    """When limit is None (default), all scraped posts are returned."""
    import scripts.pipeline.sources as sources_mod

    def fake_scrape(name, report):
        return [
            {"url": f"https://reddit.com/r/{name}/{i}", "score": i, "num_comments": 0}
            for i in range(5)
        ]

    monkeypatch.setattr(sources_mod, "_scrape_subreddit", fake_scrape)
    monkeypatch.setattr(sources_mod, "time", type("T", (), {"sleep": staticmethod(lambda _: None)})())

    report, _ = _capturing_report()
    out = sources_mod.read_reddit(["LocalLLaMA"], report)

    assert len(out) == 5


def test_discover_passes_limit_to_read_reddit(monkeypatch):
    """discover() must pass sources['limit'] to read_reddit so it caps per-sub posts."""
    import scripts.pipeline.sources as sources_mod

    captured_limit = []

    def fake_read_reddit(subs, report, limit=None):
        captured_limit.append(limit)
        return []

    monkeypatch.setattr(sources_mod, "read_reddit", fake_read_reddit)

    report, _ = _capturing_report()
    sources_mod.discover(
        {"reddit_subs": ["r/LocalLLaMA"], "rss_feeds": False, "pasted_url": None, "limit": 3},
        report,
    )

    assert captured_limit == [3]


def test_discover_respects_disabled_sources(monkeypatch):
    import scripts.pipeline.sources as sources_mod

    called = {"reddit": False, "rss": False, "url": False}

    def reddit(subs, report):
        called["reddit"] = True
        return []

    def rss(report):
        called["rss"] = True
        return []

    def url(u, report):
        called["url"] = True
        return []

    monkeypatch.setattr(sources_mod, "read_reddit", reddit)
    monkeypatch.setattr(sources_mod, "read_rss", rss)
    monkeypatch.setattr(sources_mod, "read_url", url)

    report, _ = _capturing_report()
    discover({"reddit_subs": [], "rss_feeds": False, "pasted_url": None}, report)
    assert called == {"reddit": False, "rss": False, "url": False}
