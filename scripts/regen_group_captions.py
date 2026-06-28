#!/usr/bin/env python3
"""One-off: re-draft a grouped carousel's slide captions (title + body bullets)
from each member's enriched.json using the CURRENT auto_draft prompt, rewrite
group_config.yaml in place (backing up the original), and re-render.

Usage:
    .venv/bin/python scripts/regen_group_captions.py --config output/batch/<id>/group_config.yaml
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine


def _report(stage: str, message: str, pct=None) -> None:
    print(f"  [{stage}] {message}", flush=True)


def _autopilot_dir_for(media: str) -> Path | None:
    """The member's source dir is the parent that holds enriched.json.
    media is like .../output/autopilot/<id>/media/01.mp4 or .../<id>/screenshot.png."""
    p = Path(media)
    for cand in (p.parent, p.parent.parent):
        if (cand / "enriched.json").exists():
            return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()

    cfg_path = (REPO / args.config) if not Path(args.config).is_absolute() else Path(args.config)
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    out_dir = Path(cfg["output"])

    import json
    for i, slide in enumerate(cfg.get("slides", []), 1):
        src = _autopilot_dir_for(slide.get("media", ""))
        if not src:
            print(f"slide {i}: no enriched.json for media {slide.get('media')!r} — keeping as-is")
            continue
        cand = json.loads((src / "enriched.json").read_text(encoding="utf-8"))
        full_post = cand.get("full_post") or {}
        old_title = slide.get("title")
        print(f"\nslide {i}: re-drafting from {src.name} …")
        draft = engine._draft(cand, full_post, _report)
        headline = (draft.get("headline") or cand.get("title") or old_title or "").strip()
        bullets = [str(b).strip() for b in (draft.get("body_bullets") or []) if str(b).strip()][:3]
        category = (draft.get("category") or slide.get("category") or "").strip()
        if headline:
            slide["title"] = headline
        if bullets:
            slide["body"] = " ".join(bullets)
        if category:
            slide["category"] = category
        print(f"  {old_title!r} -> {slide['title']!r}")
        print(f"    {slide['body']}")

    # back up the original config, then write the regenerated one
    backup = cfg_path.with_suffix(".yaml.bak")
    if not backup.exists():
        shutil.copy2(cfg_path, backup)
        print(f"\nbacked up original -> {backup.name}")
    cfg_path.write_text(yaml.dump(cfg, default_flow_style=False, allow_unicode=True),
                        encoding="utf-8")
    print(f"wrote regenerated {cfg_path.name}")

    # re-render the grouped carousel
    print("\nre-rendering grouped carousel …")
    import subprocess
    cmd = [str(REPO / ".venv" / "bin" / "python"),
           str(REPO / "scripts" / "make_grouped_carousel.py"),
           "--config", str(cfg_path), "--output", str(out_dir)]
    rc = subprocess.run(cmd, cwd=str(REPO)).returncode
    print(f"\n{'DONE' if rc == 0 else 'FAILED'} (exit {rc}) — output: {out_dir}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
