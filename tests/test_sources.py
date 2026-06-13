from __future__ import annotations

import hashlib

from scripts.pipeline.sources import (
    dedup_key,
    engagement_key,
    fallback_id,
)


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
    # candidate ever reaches engagement_key un-normalized, int() must protect
    # the sort from a str-vs-int comparison crash (issue major #4).
    assert engagement_key({"score": "50", "num_comments": "7"}) == (50, 7)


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
