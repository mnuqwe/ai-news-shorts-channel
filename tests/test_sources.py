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
