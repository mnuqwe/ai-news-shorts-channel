#!/usr/bin/env python3
"""Headless carousel builder — enrich + produce a carousel for each given Reddit URL.

For each URL: build a candidate, run engine.enrich() (Playwright fetch → screenshot
+ media download → draft), then engine.produce() with the carousel-static template
(frozen PNG for images; MP4 with frozen overlays for video media).

Usage:
    .venv/bin/python scripts/build_carousels.py \
        --ratio square \
        URL1 URL2 URL3 ...
"""
from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.registry import load_templates
from scripts.pipeline.sources import read_url


def _report(stage: str, message: str, pct=None) -> None:
    print(f"    [{stage}] {message}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratio", default="square")
    ap.add_argument("--template", default="carousel-static")
    ap.add_argument("urls", nargs="+")
    args = ap.parse_args()

    templates = load_templates(Path(engine.TEMPLATES_DIR))
    tmpl = next((t for t in templates if t.name == args.template), None)
    if tmpl is None:
        print(f"template {args.template} not found", file=sys.stderr)
        return 2

    results = []
    for i, url in enumerate(args.urls, 1):
        print(f"\n=== [{i}/{len(args.urls)}] {url} ===", file=sys.stderr)
        try:
            cands = read_url(url, _report)
            if not cands:
                print(f"  no candidate from {url}", file=sys.stderr)
                results.append((url, None, "no candidate (fetch failed)"))
                continue
            cand = cands[0]
            cand["ratio"] = args.ratio
            engine.enrich(cand, "carousel", _report)
            media_type = cand.get("media_type")
            has_media = bool(cand.get("media_path")) or bool(cand.get("screenshot"))
            if not has_media:
                results.append((url, None, f"no media (type={media_type})"))
                continue
            out_dir = engine.produce(cand, tmpl, "carousel", _report)
            # find the produced file
            produced = None
            for name in ("cover.mp4", "cover.png"):
                p = Path(out_dir) / name
                if p.exists():
                    produced = p
                    break
            results.append((url, str(produced) if produced else str(out_dir),
                            f"media_type={media_type}"))
        except Exception as e:  # noqa: BLE001
            print(f"  FAILED: {e}", file=sys.stderr)
            traceback.print_exc()
            results.append((url, None, f"error: {e}"))

    print(f"\n{'='*78}")
    print("BUILD RESULTS")
    print(f"{'='*78}")
    for url, out, note in results:
        status = "OK " if out else "FAIL"
        print(f"[{status}] {note}")
        print(f"        {url}")
        if out:
            print(f"        → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
