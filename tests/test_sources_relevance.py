# tests/test_sources_relevance.py
from __future__ import annotations

from scripts.pipeline import sources


def _c(title, score, relevance_via=None, **extra):
    d = {"id": "", "title": title, "source_handle": "r/x", "body": "",
         "score": score, "num_comments": 0}
    d.update(extra)
    return d


def test_apply_relevance_drops_rejects_and_annotates():
    cands = [_c("keep me", 100), _c("drop me", 999)]
    verdicts = {
        "c0": {"relevance": 9.0, "keep": True, "reason": "on-niche"},
        "c1": {"relevance": 1.0, "keep": False, "reason": "crypto"},
    }
    out = sources._apply_relevance(cands, verdicts)
    assert [c["title"] for c in out] == ["keep me"]
    assert out[0]["relevance"] == 9.0
    assert out[0]["relevance_reason"] == "on-niche"
    assert "final_score" in out[0]


def test_apply_relevance_blend_lifts_relevant_over_viral():
    # viral but low relevance vs modest but high relevance
    cands = [_c("viral junk", 10000), _c("great niche", 200)]
    verdicts = {
        "c0": {"relevance": 2.0, "keep": True, "reason": ""},
        "c1": {"relevance": 9.0, "keep": True, "reason": ""},
    }
    out = sources._apply_relevance(cands, verdicts)
    assert out[0]["title"] == "great niche"     # relevance dominates the blend


def test_apply_relevance_negative_scores_no_signflip():
    cands = [_c("a", -5), _c("b", -10)]
    verdicts = {"c0": {"relevance": 5.0, "keep": True, "reason": ""},
                "c1": {"relevance": 5.0, "keep": True, "reason": ""}}
    out = sources._apply_relevance(cands, verdicts)
    # all-negative pool -> norm_eng 0 for all -> final_score equal -> stable order, no crash
    assert {c["title"] for c in out} == {"a", "b"}
    assert all(c["final_score"] == 50.0 for c in out)


def test_apply_relevance_string_score_parsed():
    cands = [_c("k", "1.2k")]
    verdicts = {"c0": {"relevance": 5.0, "keep": True, "reason": ""}}
    out = sources._apply_relevance(cands, verdicts)
    # 1200 is the only/max score -> norm 1.0 -> final 50 + 3 = 53
    assert out[0]["final_score"] == 53.0


def test_apply_relevance_tiebreak_on_comments():
    cands = [_c("a", 100, num_comments=5), _c("b", 100, num_comments=50)]
    verdicts = {"c0": {"relevance": 5.0, "keep": True, "reason": ""},
                "c1": {"relevance": 5.0, "keep": True, "reason": ""}}
    out = sources._apply_relevance(cands, verdicts)
    assert out[0]["title"] == "b"   # equal final_score -> higher num_comments first


def test_discover_filter_off_is_engagement_sorted_baseline(monkeypatch):
    """Kill switch off -> output identical to today's (score, num_comments) sort,
    with NO relevance keys added."""
    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: False)
    raw = [_c("low", 10), _c("high", 999), _c("mid", 100)]
    monkeypatch.setattr(sources, "read_reddit", lambda subs, rep, limit=None: list(raw))
    rep = lambda *a, **k: None
    out = sources.discover({"reddit_subs": ["r/x"]}, rep)
    assert [c["title"] for c in out] == ["high", "mid", "low"]
    assert "final_score" not in out[0]      # _apply_relevance fully bypassed


def test_discover_filter_on_drops_and_reranks(monkeypatch):
    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: True)
    raw = [_c("viral junk", 10000), _c("great niche", 200), _c("crypto spam", 5000)]
    monkeypatch.setattr(sources, "read_reddit", lambda subs, rep, limit=None: list(raw))

    # viral junk -> low rel, great niche -> high rel, crypto spam -> drop.
    # Key verdicts to the SAME c{i} enumeration discover() feeds the judge (the
    # engagement-sorted pool), so the test is robust to merge_dedup_sort ordering.
    rel_by_title = {
        "viral junk": {"relevance": 3.0, "keep": True, "reason": ""},
        "great niche": {"relevance": 9.0, "keep": True, "reason": ""},
        "crypto spam": {"relevance": 0.0, "keep": False, "reason": "crypto"},
    }

    def fake_judge(cands, report, theme=None):
        return {f"c{i}": rel_by_title[c["title"]] for i, c in enumerate(cands)}
    monkeypatch.setattr("scripts.pipeline.relevance.judge_relevance", fake_judge)
    out = sources.discover({"reddit_subs": ["r/x"]}, lambda *a, **k: None)
    assert [c["title"] for c in out] == ["great niche", "viral junk"]   # crypto dropped, reranked


def test_discover_filter_on_empty_pool_no_judge(monkeypatch):
    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: True)
    monkeypatch.setattr(sources, "read_reddit", lambda subs, rep, limit=None: [])
    called = {"judge": False}
    def fake_judge(c, r, theme=None):
        called["judge"] = True
        return {}
    monkeypatch.setattr("scripts.pipeline.relevance.judge_relevance", fake_judge)
    out = sources.discover({"reddit_subs": ["r/x"]}, lambda *a, **k: None)
    assert out == [] and called["judge"] is False   # never judge an empty pool
