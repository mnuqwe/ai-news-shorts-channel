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
