#!/usr/bin/env python3
"""
autopilot_demo.py — Launch the Autopilot TUI with a STUBBED engine.

Lets you see and click through the real TUI (all 5 screens, the stall timer,
the template picker) WITHOUT any network, Playwright, Claude, or ffmpeg/render.
Every stage is instant and deterministic — use it to test the UI itself.

    .venv/bin/python scripts/autopilot_demo.py
    .venv/bin/python scripts/autopilot_demo.py --slow   # add fake delays so you
                                                         # can watch progress tick

For the REAL pipeline (live Reddit + render) use scripts/autopilot.py instead.
"""
from __future__ import annotations

import argparse
import sys
import time
import types
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

REAL_TEMPLATES = _REPO_ROOT / "renderer" / "templates"

# A handful of fake candidates spanning media types so the template picker and
# hard-filter have something interesting to rank.
_FAKE_CANDIDATES = [
    {
        "id": "p1", "title": "Anthropic ships Claude Opus 4.8 with 1M context",
        "url": "https://reddit.com/r/LocalLLaMA/p1", "score": 1240, "num_comments": 310,
        "media_type": "image", "source_handle": "r/LocalLLaMA",
        "text_length": "medium", "has_screenshot": True,
        "body": "Big context window jump. Benchmarks inside.", "warnings": [],
    },
    {
        "id": "p2", "title": "Diffusion Gemma is 4x faster but makes 6x more mistakes",
        "url": "https://reddit.com/r/MachineLearning/p2", "score": 880, "num_comments": 145,
        "media_type": "video", "source_handle": "r/MachineLearning",
        "text_length": "long", "has_screenshot": False,
        "body": "A long writeup about the speed/accuracy tradeoff " * 8, "warnings": [],
    },
    {
        "id": "p3", "title": "[D] We should set up a torrent network for open-source models",
        "url": "https://reddit.com/r/artificial/p3", "score": 720, "num_comments": 92,
        "media_type": "none", "source_handle": "r/artificial",
        "text_length": "short", "has_screenshot": False,
        "body": "Short text post.", "warnings": [],
    },
    {
        "id": "p4", "title": "Google releases Gemini 2.5 Flash — 1M tokens at $0.15/M",
        "url": "https://reddit.com/r/LocalLLaMA/p4", "score": 2100, "num_comments": 540,
        "media_type": "image", "source_handle": "r/LocalLLaMA",
        "text_length": "medium", "has_screenshot": True,
        "body": "Massive price drop. Flash-thinking variant included.", "warnings": [],
    },
    {
        "id": "p5", "title": "I fine-tuned Llama 4 on my company's docs — here's my full setup",
        "url": "https://reddit.com/r/LocalLLaMA/p5", "score": 610, "num_comments": 187,
        "media_type": "image", "source_handle": "r/LocalLLaMA",
        "text_length": "long", "has_screenshot": True,
        "body": "Used LoRA with unsloth. Full notebook attached. " * 5, "warnings": [],
    },
    {
        "id": "p6", "title": "[R] Sparse attention is all you need — 98% accuracy at 10x speed",
        "url": "https://reddit.com/r/MachineLearning/p6", "score": 490, "num_comments": 78,
        "media_type": "none", "source_handle": "r/MachineLearning",
        "text_length": "long", "has_screenshot": False,
        "body": "New paper from DeepMind proposes a sparse attention mechanism " * 6, "warnings": [],
    },
    {
        "id": "p7", "title": "OpenAI confirms GPT-5 delayed until Q3 2026",
        "url": "https://reddit.com/r/singularity/p7", "score": 3200, "num_comments": 890,
        "media_type": "image", "source_handle": "r/singularity",
        "text_length": "short", "has_screenshot": True,
        "body": "Sam tweeted it. Compute constraints cited.", "warnings": [],
    },
    {
        "id": "p8", "title": "Stable Diffusion 4 leaked — weights on HuggingFace",
        "url": "https://reddit.com/r/StableDiffusion/p8", "score": 1800, "num_comments": 412,
        "media_type": "image", "source_handle": "r/StableDiffusion",
        "text_length": "medium", "has_screenshot": True,
        "body": "Not an official release. Someone reverse-engineered the API.", "warnings": [],
    },
    {
        "id": "p9", "title": "Meta open-sources their internal AI code review tool",
        "url": "https://reddit.com/r/artificial/p9", "score": 950, "num_comments": 210,
        "media_type": "none", "source_handle": "r/artificial",
        "text_length": "medium", "has_screenshot": False,
        "body": "Called CodeGuard. Works on PRs, catches security issues.", "warnings": [],
    },
    {
        "id": "p10", "title": "xAI Grok 3 now available — benchmarks beat Claude on coding",
        "url": "https://reddit.com/r/LocalLLaMA/p10", "score": 760, "num_comments": 320,
        "media_type": "video", "source_handle": "r/LocalLLaMA",
        "text_length": "medium", "has_screenshot": False,
        "body": "Video demo attached. Impressive on HumanEval.", "warnings": [],
    },
    {
        "id": "p11", "title": "The AI bubble is popping — VCs pulling back from foundation model startups",
        "url": "https://reddit.com/r/singularity/p11", "score": 430, "num_comments": 560,
        "media_type": "none", "source_handle": "r/singularity",
        "text_length": "long", "has_screenshot": False,
        "body": "Sequoia memo leaked. Only infra and applied AI getting funded now. " * 4, "warnings": [],
    },
    {
        "id": "p12", "title": "Mistral releases Codestral 2 — best open coding model yet",
        "url": "https://reddit.com/r/LocalLLaMA/p12", "score": 1100, "num_comments": 195,
        "media_type": "image", "source_handle": "r/LocalLLaMA",
        "text_length": "medium", "has_screenshot": True,
        "body": "Apache 2.0 license. 32k context. Beats DeepSeek V3 on SWE-bench.", "warnings": [],
    },
]


def _make_stub_engine(slow: bool) -> types.SimpleNamespace:
    delay = 0.6 if slow else 0.0

    def discover(sources, report):
        report("discover", "scanning sources…", None)
        if delay:
            time.sleep(delay)
        report("discover", f"found {len(_FAKE_CANDIDATES)} candidates", 1.0)
        # return copies so re-runs don't mutate the module-level list
        return [dict(c) for c in _FAKE_CANDIDATES]

    def enrich(candidate, fmt, report):
        for pct, msg in ((0.2, "fetching post…"), (0.5, "downloading media…"),
                         (0.8, "drafting copy…")):
            report("enrich", msg, pct)
            if delay:
                time.sleep(delay)
        # Demo the video-download-failure warning path on the video candidate.
        if candidate.get("media_type") == "video":
            candidate.setdefault("warnings", []).append(
                "video couldn't download — used screenshot")
        candidate["draft"] = {
            "headline": candidate["title"][:40],
            "hook": candidate["title"][:60],
            "body_bullets": ["Point one", "Point two", "Point three"],
            "cta": "Follow @binaryfeed for more",
        }
        report("enrich", "enriched", 1.0)
        return candidate

    def produce(item_or_candidate, template, fmt, report, cancel_event=None):
        for pct, msg in ((0.3, "staging composition…"), (0.6, "rendering…"),
                         (0.9, "muxing audio…")):
            report("produce", msg, pct)
            if delay:
                # responsive to cancel while "rendering"
                for _ in range(int(delay * 10)):
                    if cancel_event is not None and cancel_event.is_set():
                        raise _DemoCancelled("cancelled")
                    time.sleep(0.1)
        report("produce", "produced", 1.0)
        cand = getattr(item_or_candidate, "candidate", item_or_candidate)
        out = Path(f"/tmp/autopilot-demo/{cand.get('id', 'out')}")
        out.mkdir(parents=True, exist_ok=True)
        return out

    return types.SimpleNamespace(
        discover=discover, enrich=enrich, produce=produce,
        CancelledError=_DemoCancelled, TEMPLATES_DIR=REAL_TEMPLATES,
    )


class _DemoCancelled(Exception):
    pass


def main() -> None:
    ap = argparse.ArgumentParser(description="Launch the Autopilot TUI with a stub engine (no network/render).")
    ap.add_argument("--slow", action="store_true",
                    help="Add fake per-step delays so you can watch progress + the stall timer tick.")
    args = ap.parse_args()

    from scripts.tui.app import AutopilotApp
    AutopilotApp(engine=_make_stub_engine(slow=args.slow)).run()


if __name__ == "__main__":
    main()
