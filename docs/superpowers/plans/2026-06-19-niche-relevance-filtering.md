# Niche-Relevance Filtering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make live discovery hard-drop off-niche posts and re-rank survivors by an LLM relevance score blended with engagement, instead of sorting on raw upvotes alone.

**Architecture:** A new pure module `scripts/pipeline/relevance.py` holds an LLM judge (`judge_relevance`) that scores every scraped candidate against an editable `channel.yaml` niche profile and returns keep/drop verdicts keyed by a synthetic per-call key. `discover()` in `sources.py` calls it after dedup, then `_apply_relevance` (also in `sources.py`) drops rejects and blend-sorts survivors. Everything fails open — a broken judge keeps the whole pool. A `relevance_filter` flag in `channel.yaml` is the master kill switch.

**Tech Stack:** Python 3.14, `anthropic` SDK + `claude` CLI (both already used by `ranking.py`/`auto_draft.py` — no new deps), PyYAML, pytest.

**Spec:** `docs/superpowers/specs/2026-06-18-niche-relevance-filtering-design.md`

---

## File Structure

| File | Responsibility | Action |
|------|----------------|--------|
| `channel.yaml` | Editable niche profile + `relevance_filter` kill switch | Create |
| `scripts/pipeline/relevance.py` | LLM judge: prompt build, API/CLI invocation, verdict normalization, coverage/fail-open logic, config gate | Create |
| `scripts/pipeline/sources.py` | `_apply_relevance` (drop+annotate+blend-sort) + wire judge into `discover()` under heartbeat | Modify |
| `tests/test_relevance.py` | Unit tests for the judge + normalization + gate | Create |
| `tests/test_sources_relevance.py` | Integration tests for `_apply_relevance` + `discover()` wiring | Create |
| `BACKLOG.md` | Mark niche-ranking item complete | Modify |

**Boundary rationale:** `relevance.py` is pure judging — it never imports `sources.py`, so no circular import. `_apply_relevance` lives in `sources.py` because it consumes `_parse_count`/`num_comments` already defined there; `sources.py` imports `judge_relevance` + `_relevance_enabled` from `relevance.py` (one direction only).

**Synthetic-key contract (critical):** `judge_relevance(candidates, report)` returns `{ "c{i}": verdict }` where `c{i}` is `f"c{i}"` for `candidates[i]`. `_apply_relevance(candidates, verdicts)` re-enumerates the same list in the same order to rebuild `c{i}` keys and look up each verdict. Both enumerate the identical list, so keys align without depending on candidate `id` (which is often `""`).

---

## Task 1: Create the niche profile `channel.yaml`

**Files:**
- Create: `channel.yaml`

- [ ] **Step 1: Write the file**

```yaml
# channel.yaml — defines what this channel covers, for relevance judging.
# The relevance judge (scripts/pipeline/relevance.py) reads this as its rubric.
# Edit this prose to change the niche; no code changes needed.
name: BinaryFeed
audience: "Builders, ML engineers, and AI-curious developers"

# Master kill switch. true = LLM relevance filter runs in discovery.
# false (or this file absent/malformed) = today's behavior (engagement-only sort).
relevance_filter: true

niche: |
  AI and machine learning news for people who build. Model releases,
  research breakthroughs, dev tools, agentic systems, open-weights drops,
  benchmarks, and the occasional sharp industry take.
in_scope:
  - New model / product releases (any lab)
  - Research papers with a concrete result
  - Dev tools, agent frameworks, open-source AI
  - Benchmarks, capability demos, "built with X" showcases
out_of_scope:
  - Crypto / web3 / token noise
  - Generic startup or VC drama with no AI substance
  - Pure memes with no informational hook
  - Politics, unless it's directly AI policy
tone_fit: "Substance over hype. A post should give us something real to say."
```

- [ ] **Step 2: Verify it parses**

Run: `.venv/bin/python -c "import yaml; d=yaml.safe_load(open('channel.yaml')); print(d['relevance_filter'], d['name'])"`
Expected: `True BinaryFeed`

- [ ] **Step 3: Confirm not gitignored**

Run: `git check-ignore channel.yaml; echo "exit=$?"`
Expected: `exit=1` (not ignored)

- [ ] **Step 4: Commit**

```bash
git add channel.yaml
git commit -m "feat: add channel.yaml niche profile for relevance filtering"
```

---

## Task 2: `relevance.py` constants, profile loader, kill-switch gate

**Files:**
- Create: `scripts/pipeline/relevance.py`
- Test: `tests/test_relevance.py`

- [ ] **Step 1: Write failing tests for the gate + profile loader**

Create `tests/test_relevance.py`:

```python
# tests/test_relevance.py
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.pipeline import relevance


class _Recorder:
    """Stand-in for the Report callback; records (stage, message, pct) tuples."""
    def __init__(self):
        self.calls: list[tuple[str, str, float | None]] = []
    def __call__(self, stage: str, message: str, pct: float | None = None) -> None:
        self.calls.append((stage, message, pct))


def _write_channel(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "channel.yaml"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


def test_relevance_enabled_true(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: true\nname: X\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is True


def test_relevance_enabled_false_when_flag_false(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: false\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_when_key_absent(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "name: X\nniche: stuff\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", tmp_path / "nope.yaml")
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_on_malformed_yaml(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: true\n  bad: : :\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_channel_profile_returns_dict(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "name: BinaryFeed\nniche: AI news\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    prof = relevance._channel_profile()
    assert prof["name"] == "BinaryFeed"


def test_channel_profile_empty_on_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", tmp_path / "nope.yaml")
    assert relevance._channel_profile() == {}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.pipeline.relevance'`

- [ ] **Step 3: Write the module skeleton**

Create `scripts/pipeline/relevance.py`:

```python
# scripts/pipeline/relevance.py
"""Niche-relevance judge for live discovery.

judge_relevance() scores every scraped candidate 0-10 against the editable
channel.yaml niche profile and returns keep/drop verdicts. It NEVER raises:
any failure (no client, exception, malformed output, max_tokens truncation,
coverage below floor) degrades to "keep everything, neutral relevance".

Mirrors scripts/pipeline/ranking.py (tier-dispatch + normalize) and
scripts/auto_draft.py (claude -p template). Reuses RANK_MODEL — one source of
truth for the model id.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml  # type: ignore

from . import Report
from .ranking import RANK_MODEL  # single source of truth for the Sonnet model id

log = logging.getLogger("pipeline.relevance")

REPO_ROOT = Path(__file__).resolve().parents[2]
CHANNEL_YAML = REPO_ROOT / "channel.yaml"

# Tunables (all enforced in code; JSON-schema bounds are advisory only).
BODY_TRUNCATE = 300          # chars of body sent to the judge (not tokens)
NEUTRAL_SCORE = 5.0          # mid-scale fallback relevance
COVERAGE_FLOOR = 0.5         # < this fraction matched -> whole call treated as failed

RELEVANCE_TOOL: dict[str, Any] = {
    "name": "judge_relevance",
    "description": "Score each candidate 0-10 for fit to the channel niche, and keep or drop it.",
    "input_schema": {
        "type": "object",
        "required": ["verdicts"],
        "properties": {
            "verdicts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["key", "relevance", "keep", "reason"],
                    "properties": {
                        # synthetic per-call key (c0, c1, ...), echoed back — NOT the candidate id
                        "key": {"type": "string"},
                        "relevance": {"type": "number", "minimum": 0, "maximum": 10},
                        "keep": {"type": "boolean"},
                        "reason": {"type": "string"},  # prompt asks <=12 words; NOT validated
                    },
                },
            },
        },
    },
}


def _channel_profile() -> dict[str, Any]:
    """Load channel.yaml as a dict. Returns {} on missing/malformed (caller decides)."""
    try:
        if not CHANNEL_YAML.exists():
            return {}
        return yaml.safe_load(CHANNEL_YAML.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _relevance_enabled() -> bool:
    """Master kill switch. True only when channel.yaml exists, parses, and sets
    relevance_filter: true. Absent key / missing file / malformed -> False (fail-safe)."""
    return bool(_channel_profile().get("relevance_filter", False))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q`
Expected: PASS (7 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/relevance.py tests/test_relevance.py
git commit -m "feat(relevance): module skeleton, channel.yaml loader, kill-switch gate"
```

---

## Task 3: Prompt builder + verdict normalization (pure core)

**Files:**
- Modify: `scripts/pipeline/relevance.py`
- Test: `tests/test_relevance.py`

- [ ] **Step 1: Write failing tests**

Append to `tests/test_relevance.py`:

```python
def _cands(n: int) -> list[dict]:
    return [{"id": "", "title": f"Post {i}", "source_handle": "r/x",
             "body": "b" * 500, "score": i} for i in range(n)]


def test_build_prompt_uses_synthetic_keys_and_truncates_body():
    prof = {"name": "BF", "niche": "AI news", "out_of_scope": ["crypto"]}
    prompt = relevance._build_relevance_prompt(_cands(2), prof)
    assert "c0" in prompt and "c1" in prompt
    assert "AI news" in prompt           # rubric embedded
    # body truncated to BODY_TRUNCATE chars (the 500-char body must not appear whole)
    assert "b" * (relevance.BODY_TRUNCATE + 1) not in prompt


def test_normalize_clamps_and_defaults():
    raw = [
        {"key": "c0", "relevance": 11, "keep": True, "reason": "x"},   # over -> 10
        {"key": "c1", "relevance": -3, "keep": True, "reason": "x"},   # under -> 0
        {"key": "c2", "relevance": "high", "keep": True, "reason": ""},# non-numeric -> neutral
        {"key": "c3", "relevance": None, "keep": True, "reason": ""},  # null -> neutral
        {"key": "c4", "relevance": 7},                                  # missing keep -> True
        {"key": "c5", "keep": True},                                    # missing relevance -> neutral
    ]
    out = relevance._normalize_verdicts(raw)
    assert out["c0"]["relevance"] == 10.0
    assert out["c1"]["relevance"] == 0.0
    assert out["c2"]["relevance"] == relevance.NEUTRAL_SCORE
    assert out["c3"]["relevance"] == relevance.NEUTRAL_SCORE
    assert out["c4"]["keep"] is True
    assert out["c5"]["relevance"] == relevance.NEUTRAL_SCORE


def test_normalize_skips_keyless_rows():
    out = relevance._normalize_verdicts([{"relevance": 5, "keep": True}])
    assert out == {}


def test_neutral_all_keeps_all():
    out = relevance._neutral_all(_cands(3))
    assert set(out) == {"c0", "c1", "c2"}
    assert all(v["keep"] and v["relevance"] == relevance.NEUTRAL_SCORE for v in out.values())
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q -k "prompt or normalize or neutral"`
Expected: FAIL — `AttributeError: module ... has no attribute '_build_relevance_prompt'`

- [ ] **Step 3: Implement the pure helpers**

Append to `scripts/pipeline/relevance.py`:

```python
def _candidate_view(candidates: list[dict]) -> list[dict]:
    """Compact projection sent to the judge — synthetic key + minimal fields ONLY.
    Never serialize the full candidate dict (it carries the bulky `raw` passthrough)."""
    view = []
    for i, c in enumerate(candidates):
        view.append({
            "key": f"c{i}",
            "title": c.get("title") or "",
            "source": c.get("source_handle") or "",
            "body": (c.get("body") or "")[:BODY_TRUNCATE],
        })
    return view


def _build_relevance_prompt(candidates: list[dict], profile: dict[str, Any]) -> str:
    """Embed channel.yaml as the rubric + the compact candidate view."""
    lines: list[str] = []
    lines.append("You are the content editor for a short-form video channel.")
    lines.append("Judge each post for fit to THIS channel's niche.\n")
    lines.append("# Channel profile (the rubric)")
    lines.append(f"name: {profile.get('name', '')}")
    lines.append(f"audience: {profile.get('audience', '')}")
    lines.append(f"niche: {profile.get('niche', '')}")
    if profile.get("in_scope"):
        lines.append("in_scope: " + "; ".join(str(s) for s in profile["in_scope"]))
    if profile.get("out_of_scope"):
        lines.append("out_of_scope: " + "; ".join(str(s) for s in profile["out_of_scope"]))
    if profile.get("tone_fit"):
        lines.append(f"tone_fit: {profile['tone_fit']}")
    lines.append("\n# Posts to judge")
    lines.append(json.dumps(_candidate_view(candidates), ensure_ascii=False))
    lines.append(
        "\nCall judge_relevance ONCE with one verdict per post. Echo each post's "
        '"key" exactly. relevance is 0-10 (10 = perfectly on-niche). keep=false for '
        "clearly off-niche posts (out_of_scope). Keep each reason under ~12 words."
    )
    return "\n".join(lines)


def _normalize_verdicts(raw: list[dict]) -> dict[str, dict]:
    """Map verdict rows to {synthetic_key: {relevance, keep, reason}}, clamping every
    field. A bad field degrades to neutral/keep; it must NEVER raise (an uncaught
    raise would discard the whole batch via the outer fail-open)."""
    out: dict[str, dict] = {}
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        key = r.get("key")
        if not key:
            continue
        try:
            relevance_val = max(0.0, min(10.0, float(r.get("relevance", NEUTRAL_SCORE))))
        except (TypeError, ValueError):
            relevance_val = NEUTRAL_SCORE
        out[str(key)] = {
            "relevance": relevance_val,
            "keep": bool(r.get("keep", True)),
            "reason": str(r.get("reason", "")),
        }
    return out


def _neutral_all(candidates: list[dict]) -> dict[str, dict]:
    """Fail-open verdict set: keep every candidate at the neutral score."""
    return {
        f"c{i}": {"relevance": NEUTRAL_SCORE, "keep": True, "reason": "fail-open"}
        for i in range(len(candidates))
    }
```

- [ ] **Step 4: Run to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/relevance.py tests/test_relevance.py
git commit -m "feat(relevance): prompt builder + verdict normalization (clamp/default, never raise)"
```

---

## Task 4: `judge_relevance` orchestration (API/CLI/fail-open + guards)

**Files:**
- Modify: `scripts/pipeline/relevance.py`
- Test: `tests/test_relevance.py`

- [ ] **Step 1: Write failing tests (fake client mirrors test_ranking.py)**

Append to `tests/test_relevance.py`:

```python
# --- fakes (mirror tests/test_ranking.py) ---
class _FakeBlock:
    def __init__(self, type_: str, input_: dict | None = None):
        self.type = type_
        self.input = input_ or {}

class _FakeResp:
    def __init__(self, blocks, stop_reason="end_turn"):
        self.content = blocks
        self.stop_reason = stop_reason

class _FakeMessages:
    def __init__(self, resp=None, exc=None):
        self._resp, self._exc, self.create_kwargs = resp, exc, None
    def create(self, **kwargs):
        self.create_kwargs = kwargs
        if self._exc is not None:
            raise self._exc
        return self._resp

class _FakeAnthropic:
    last_instance = None
    def __init__(self, *, resp=None, exc=None):
        self.messages = _FakeMessages(resp=resp, exc=exc)
    @classmethod
    def factory(cls, *, resp=None, exc=None):
        def _make(api_key):
            inst = cls(resp=resp, exc=exc)
            cls.last_instance = inst
            return inst
        return _make


def _verdict_block(verdicts, stop_reason="end_turn"):
    return _FakeResp([_FakeBlock("tool_use", {"verdicts": verdicts})], stop_reason)


def test_judge_api_path_maps_verdicts(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML",
                        _write_channel(tmp_path, "name: BF\nniche: AI\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    resp = _verdict_block([
        {"key": "c0", "relevance": 9, "keep": True, "reason": "on-niche"},
        {"key": "c1", "relevance": 1, "keep": False, "reason": "crypto"},
    ])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert out["c0"]["keep"] is True and out["c0"]["relevance"] == 9.0
    assert out["c1"]["keep"] is False
    # max_tokens was sized to the pool, tool_choice forced
    kwargs = _FakeAnthropic.last_instance.messages.create_kwargs
    assert kwargs["tool_choice"] == {"type": "tool", "name": "judge_relevance"}
    assert kwargs["model"] == "claude-sonnet-4-5"


def test_judge_fail_open_on_exception(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML",
                        _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic",
                        _FakeAnthropic.factory(exc=RuntimeError("boom")))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    assert set(out) == {"c0", "c1", "c2"}
    assert all(v["keep"] for v in out.values())


def test_judge_fail_open_no_client(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert all(v["relevance"] == relevance.NEUTRAL_SCORE for v in out.values())


def test_judge_max_tokens_truncation_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    resp = _verdict_block(
        [{"key": "c0", "relevance": 9, "keep": True, "reason": "x"}],
        stop_reason="max_tokens",
    )
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    # truncation -> whole call discarded -> neutral keep-all for all 3
    assert all(v["reason"] == "fail-open" for v in out.values())


def test_judge_low_coverage_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    # only 1 of 4 matched -> coverage 0.25 < floor -> fail open
    resp = _verdict_block([{"key": "c0", "relevance": 9, "keep": True, "reason": "x"}])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(4), _Recorder())
    assert all(v["reason"] == "fail-open" for v in out.values())


def test_judge_ignores_hallucinated_keys_and_fills_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    # 3 candidates; model returns c0, c1 (coverage 0.67 ok), plus bogus "zzz"
    resp = _verdict_block([
        {"key": "c0", "relevance": 8, "keep": True, "reason": "x"},
        {"key": "c1", "relevance": 2, "keep": False, "reason": "y"},
        {"key": "zzz", "relevance": 5, "keep": True, "reason": "ghost"},
    ])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    assert "zzz" not in out                       # hallucinated key dropped
    assert out["c0"]["keep"] is True
    assert out["c2"]["keep"] is True              # omitted -> default keep+neutral
    assert out["c2"]["relevance"] == relevance.NEUTRAL_SCORE


def test_judge_empty_pool(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    assert relevance.judge_relevance([], _Recorder()) == {}


def test_judge_cli_path(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(relevance.shutil, "which", lambda _: "/usr/bin/claude")

    class _Proc:
        returncode = 0
        stdout = '[{"key":"c0","relevance":7,"keep":true,"reason":"ok"},' \
                 '{"key":"c1","relevance":3,"keep":false,"reason":"no"}]'
        stderr = ""
    monkeypatch.setattr(relevance.subprocess, "run", lambda *a, **k: _Proc())
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert out["c0"]["relevance"] == 7.0 and out["c1"]["keep"] is False
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q -k judge`
Expected: FAIL — `AttributeError: ... has no attribute 'judge_relevance'`

- [ ] **Step 3: Implement the orchestration**

Append to `scripts/pipeline/relevance.py`:

```python
def _max_tokens_for(n: int) -> int:
    """Size the output budget to the pool so a large verdict array isn't truncated."""
    return min(8192, 64 + 48 * n)


def _finalize(verdicts: dict[str, dict], candidates: list[dict]) -> dict[str, dict]:
    """Drop hallucinated keys, enforce coverage floor, fill omitted candidates.
    Returns either the merged verdict set or a full neutral keep-all on low coverage."""
    valid_keys = {f"c{i}" for i in range(len(candidates))}
    matched = {k: v for k, v in verdicts.items() if k in valid_keys}
    dropped = len(verdicts) - len(matched)
    if dropped:
        log.warning("relevance: dropped %d hallucinated verdict key(s)", dropped)
    coverage = (len(matched) / len(candidates)) if candidates else 1.0
    if coverage < COVERAGE_FLOOR:
        log.warning("relevance: coverage %.0f%% < floor — failing open", coverage * 100)
        return _neutral_all(candidates)
    # fill any omitted candidate with default keep+neutral
    for i in range(len(candidates)):
        matched.setdefault(f"c{i}", {"relevance": NEUTRAL_SCORE, "keep": True, "reason": ""})
    return matched


def _judge_via_api(candidates: list[dict], profile: dict) -> dict[str, dict]:
    """Single Anthropic call with the forced tool. Raises on truncation or any error."""
    from anthropic import Anthropic
    resp = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
        model=RANK_MODEL,
        max_tokens=_max_tokens_for(len(candidates)),
        tools=[RELEVANCE_TOOL],
        tool_choice={"type": "tool", "name": "judge_relevance"},
        messages=[{"role": "user",
                   "content": _build_relevance_prompt(candidates, profile)}],
    )
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise RuntimeError("relevance judge truncated (max_tokens)")
    tool_use = next(b for b in resp.content if b.type == "tool_use")
    return _normalize_verdicts(tool_use.input.get("verdicts", []))


def _judge_via_cli(candidates: list[dict], profile: dict) -> dict[str, dict]:
    """Judge via the `claude` CLI. Asks for a bare JSON verdicts array. Raises on error."""
    prompt = (
        _build_relevance_prompt(candidates, profile)
        + '\n\nRespond with ONLY a JSON array (no markdown, no prose) of objects: '
        '[{"key": <key>, "relevance": <0-10>, "keep": <bool>, "reason": <string>}]. '
        "One object per post above, echoing each key exactly."
    )
    proc = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI failed (exit {proc.returncode}): {proc.stderr[:300]}")
    out = proc.stdout.strip()
    if "```json" in out:
        out = out.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in out:
        out = out.split("```", 1)[1].split("```", 1)[0].strip()
    raw = json.loads(out)
    if not isinstance(raw, list):
        raise RuntimeError("claude CLI did not return a JSON array of verdicts")
    return _normalize_verdicts(raw)


def judge_relevance(candidates: list[dict], report: Report) -> dict[str, dict]:
    """Score candidates against channel.yaml. Returns {c{i}: {relevance, keep, reason}}.

    Path (first available wins; any failure cascades): Anthropic API -> claude CLI
    -> fail open (neutral keep-all). NEVER raises; NEVER returns a partial/empty set
    for a non-empty pool."""
    if not candidates:
        return {}
    report("discover", f"judging relevance of {len(candidates)} posts…", None)
    profile = _channel_profile()

    verdicts: dict[str, dict] | None = None
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            verdicts = _judge_via_api(candidates, profile)
        except Exception as e:  # noqa: BLE001 — cascade to CLI/fail-open
            log.warning("relevance API failed, trying CLI/fail-open: %s", e)
            verdicts = None
    if verdicts is None and shutil.which("claude"):
        try:
            verdicts = _judge_via_cli(candidates, profile)
        except Exception as e:  # noqa: BLE001 — cascade to fail-open
            log.warning("relevance CLI failed, failing open: %s", e)
            verdicts = None
    if verdicts is None:
        return _neutral_all(candidates)
    return _finalize(verdicts, candidates)
```

- [ ] **Step 4: Run to verify all pass**

Run: `.venv/bin/python -m pytest tests/test_relevance.py -q`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/relevance.py tests/test_relevance.py
git commit -m "feat(relevance): judge_relevance API/CLI/fail-open with coverage + truncation guards"
```

---

## Task 5: `_apply_relevance` blend + drop + sort (in sources.py)

**Files:**
- Modify: `scripts/pipeline/sources.py`
- Test: `tests/test_sources_relevance.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_sources_relevance.py`:

```python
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
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_sources_relevance.py -q`
Expected: FAIL — `AttributeError: module 'scripts.pipeline.sources' has no attribute '_apply_relevance'`

- [ ] **Step 3: Implement `_apply_relevance`**

Add to `scripts/pipeline/sources.py` immediately after `_merge_dedup_sort` (around line 350):

```python
# Blend weights: relevance is dominant (0..100), engagement is a lift (0..30).
RELEVANCE_WEIGHT = 10.0
ENGAGEMENT_WEIGHT = 3.0


def _apply_relevance(candidates: list[dict], verdicts: dict[str, dict]) -> list[dict]:
    """Drop !keep candidates, annotate survivors with relevance/reason/final_score,
    and sort DESC by final_score (tiebroken by num_comments).

    verdicts is keyed by synthetic key 'c{i}' aligned to candidates[i] — the SAME
    enumeration judge_relevance used, so a candidate's own (often empty) id is never
    relied on. Engagement is normalized on a zero-floored basis so negative Reddit
    scores can't sign-flip the ranking."""
    survivors: list[dict] = []
    for i, c in enumerate(candidates):
        v = verdicts.get(f"c{i}", {"relevance": 5.0, "keep": True, "reason": ""})
        if not v.get("keep", True):
            continue
        c["relevance"] = float(v.get("relevance", 5.0))
        c["relevance_reason"] = str(v.get("reason", ""))
        survivors.append(c)

    pos = lambda c: max(0, _parse_count(c.get("score")))
    max_pos = max((pos(c) for c in survivors), default=0)
    for c in survivors:
        norm_eng = (pos(c) / max_pos) if max_pos > 0 else 0.0
        c["final_score"] = round(
            c["relevance"] * RELEVANCE_WEIGHT + norm_eng * ENGAGEMENT_WEIGHT, 4
        )
    survivors.sort(
        key=lambda c: (-c["final_score"], -_parse_count(c.get("num_comments"))),
    )
    return survivors
```

- [ ] **Step 4: Run to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_sources_relevance.py -q`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/sources.py tests/test_sources_relevance.py
git commit -m "feat(sources): _apply_relevance blend + drop + sort (zero-floored, comments tiebreak)"
```

---

## Task 6: Wire judge into `discover()` under the heartbeat

**Files:**
- Modify: `scripts/pipeline/sources.py` (imports + `discover()` around line 352-376)
- Test: `tests/test_sources_relevance.py`

- [ ] **Step 1: Write failing integration tests**

Append to `tests/test_sources_relevance.py`:

```python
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

    def fake_judge(cands, report):
        # c0 viral junk (low rel), c1 great niche (high rel), c2 crypto (drop)
        return {
            "c0": {"relevance": 3.0, "keep": True, "reason": ""},
            "c1": {"relevance": 9.0, "keep": True, "reason": ""},
            "c2": {"relevance": 0.0, "keep": False, "reason": "crypto"},
        }
    monkeypatch.setattr("scripts.pipeline.relevance.judge_relevance", fake_judge)
    out = sources.discover({"reddit_subs": ["r/x"]}, lambda *a, **k: None)
    assert [c["title"] for c in out] == ["great niche", "viral junk"]   # crypto dropped, reranked


def test_discover_filter_on_empty_pool_no_judge(monkeypatch):
    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: True)
    monkeypatch.setattr(sources, "read_reddit", lambda subs, rep, limit=None: [])
    called = {"judge": False}
    def fake_judge(c, r):
        called["judge"] = True
        return {}
    monkeypatch.setattr("scripts.pipeline.relevance.judge_relevance", fake_judge)
    out = sources.discover({"reddit_subs": ["r/x"]}, lambda *a, **k: None)
    assert out == [] and called["judge"] is False   # never judge an empty pool
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_sources_relevance.py -q -k discover`
Expected: FAIL (filter-on test sees unfiltered output; relevance not wired in)

- [ ] **Step 3: Wire `discover()`**

In `scripts/pipeline/sources.py`, add the import near the other pipeline imports at the top (after the `from scripts.fetch_reddit import ...` block):

```python
from scripts.pipeline import relevance as _relevance
```

Replace the tail of `discover()` (currently `pool = _merge_dedup_sort(pool)` → `return pool`) with:

```python
    pool = _merge_dedup_sort(pool)

    # Niche-relevance pass (gated by channel.yaml relevance_filter). Runs under
    # the existing heartbeat so the 15-30s judge call doesn't trip the stall timer.
    if pool and _relevance.relevance_enabled():
        stop = threading.Event()
        hb = threading.Thread(
            target=_heartbeat, args=(report, stop, "judging relevance…"), daemon=True
        )
        hb.start()
        try:
            verdicts = _relevance.judge_relevance(pool, report)
        finally:
            stop.set()
            hb.join(timeout=5)
        before = len(pool)
        pool = _apply_relevance(pool, verdicts)
        log.info("relevance: kept %d / %d", len(pool), before)

    report("discover", f"found {len(pool)} candidates", 1.0)
    return pool
```

- [ ] **Step 4: Expose `relevance_enabled` as public on the relevance module**

In `scripts/pipeline/relevance.py`, add a public alias right after `_relevance_enabled` is defined (the integration calls `relevance.relevance_enabled()`; tests monkeypatch `_relevance_enabled` — keep the public one delegating so both work):

```python
def relevance_enabled() -> bool:
    """Public gate used by sources.discover(); delegates to _relevance_enabled."""
    return _relevance_enabled()
```

Note: the `test_discover_*` tests monkeypatch `_relevance_enabled`, and `relevance_enabled()` calls it at runtime, so the patch takes effect.

- [ ] **Step 5: Run to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_sources_relevance.py -q`
Expected: PASS (all)

- [ ] **Step 6: Guard the existing dedup/sort test against the now-shipping filter**

`tests/test_sources.py::test_discover_fans_out_merges_dedups_sorts` calls the real
`discover()` and asserts an exact `(score, num_comments)` order. Because `channel.yaml`
now ships `relevance_filter: true`, that test would invoke the judge (fail-open in CI →
re-sorts by the blend) and break. It tests merge/dedup/sort, NOT relevance — so pin the
filter OFF for it. Add this line as the FIRST line inside that test function (right after
`import scripts.pipeline.sources as sources_mod`):

```python
    monkeypatch.setattr("scripts.pipeline.relevance._relevance_enabled", lambda: False)
```

- [ ] **Step 7: Run that test to confirm green**

Run: `.venv/bin/python -m pytest tests/test_sources.py::test_discover_fans_out_merges_dedups_sorts -q`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add scripts/pipeline/sources.py scripts/pipeline/relevance.py tests/test_sources_relevance.py tests/test_sources.py
git commit -m "feat(sources): wire relevance judge into discover() under heartbeat, gated by kill switch"
```

---

## Task 7: Full-suite regression + BACKLOG update

**Files:**
- Modify: `BACKLOG.md`

- [ ] **Step 1: Run the entire test suite**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS — all prior tests (203) plus the new relevance tests, zero failures.

- [ ] **Step 2: Smoke-test the kill switch offline (no API key, no CLI)**

Run:
```bash
.venv/bin/python -c "
from scripts.pipeline import relevance
print('enabled:', relevance.relevance_enabled())   # True (channel.yaml ships relevance_filter: true)
"
```
Expected: `enabled: True`

- [ ] **Step 3: Mark the BACKLOG item done**

In `BACKLOG.md`, change the niche line under `## Ranking / Discovery` to:

```markdown
- [x] ~~Rank candidates by content-niche relevance~~ — DONE: LLM relevance judge in discovery, configurable via channel.yaml (see docs/superpowers/specs/2026-06-18-niche-relevance-filtering-design.md)
```

- [ ] **Step 4: Commit**

```bash
git add BACKLOG.md
git commit -m "docs: mark niche-relevance ranking backlog item complete"
```

---

## Self-Review Notes (for the executor)

- **Spec coverage:** channel.yaml (T1) · judge module + gate (T2) · prompt/normalize (T3) · API/CLI/fail-open + coverage/truncation guards (T4) · blend/drop/sort with zero-floor + tiebreak (T5) · discover wiring + heartbeat + kill-switch bypass + existing-test guard (T6) · regression + docs (T7). Every spec section maps to a task.
- **Existing-suite impact:** only `test_sources.py::test_discover_fans_out_merges_dedups_sorts` calls the real `discover()`; T6 step 6 pins the filter OFF for it. `test_engine_headless.py` monkeypatches `engine._sources.discover`, and TUI tests inject a stub `discover` via the engine — none trigger the judge.
- **Gate naming:** tests monkeypatch the private `_relevance_enabled`; `discover()` calls the public `relevance_enabled()` which delegates to it at runtime, so a patch on the private name is honored. Both must stay — do not collapse them.
- **Fail-open invariant:** `judge_relevance` returns `_neutral_all` on every failure branch; `_apply_relevance` defaults missing keys to keep+neutral. A non-empty pool can never come back empty because of the judge.
- **Synthetic-key alignment:** `judge_relevance` and `_apply_relevance` both enumerate `candidates` in order to build `c{i}` — never the candidate's own `id`.
- **Type consistency:** verdict dict shape `{relevance: float, keep: bool, reason: str}` is identical across `_normalize_verdicts`, `_neutral_all`, `_finalize`, and `_apply_relevance`. Model id is `RANK_MODEL` everywhere (imported, never re-literal'd).
- **No new deps:** only `anthropic` (optional, already used) + stdlib + PyYAML.
