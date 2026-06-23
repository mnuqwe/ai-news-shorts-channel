#!/usr/bin/env python3
"""run_pipeline.py — the full daily pipeline, emitting STRUCTURED STAGE MARKERS
so a UI (or any consumer) can track stage-by-stage progress.

It runs the same engine as the Autopilot TUI / run_batch.py:

    Stage 1  DISCOVER   scrape subreddits + LLM niche-relevance rank
    Stage 2  ENRICH     per top-N item: screenshot + media + AI draft
    Stage 3  PRODUCE    per item: render a 9:16 video or 1:1 carousel
    Stage 4  DONE        summary

Alongside normal human log lines, it prints machine-readable markers on their
own line, prefixed with `@@STAGE ` followed by compact JSON, e.g.

    @@STAGE {"stage":"discover","status":"start"}
    @@STAGE {"stage":"discover","status":"done","count":15,"top":3}
    @@STAGE {"stage":"enrich","status":"item","i":1,"n":3,"title":"...","ok":true}
    @@STAGE {"stage":"produce","status":"item","i":1,"n":3,"fmt":"carousel","out":"/abs/path","ok":true}
    @@STAGE {"stage":"done","status":"done","produced":3,"total":3}

A stage's `status:"done"` is the signal that the next stage may begin; the UI
turns the stage card green and advances. `status:"error"` carries `error`.

Usage:
    .venv/bin/python scripts/run_pipeline.py --top 3
    .venv/bin/python scripts/run_pipeline.py --top 3 --subreddits r/LocalLLaMA,r/ClaudeAI
    .venv/bin/python scripts/run_pipeline.py --top 3 --order carousel,video,carousel
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.registry import load_templates

DEFAULT_SUBREDDITS = ["r/LocalLLaMA", "r/ClaudeAI", "r/singularity",
                      "r/MachineLearning", "r/artificial"]

FORMAT_TEMPLATE = {"video": "diy-style", "carousel": "carousel-static"}

# UI-facing output formats the user can pick (any combination):
#   reel     -> a 9:16 narrated video per item        (diy-style)
#   carousel -> a 1:1 single-post carousel per item   (carousel-static)
#   grouped  -> ONE roundup carousel for the whole run (cover + 1 slide/item)
VALID_FORMATS = ("reel", "carousel", "grouped")


def marker(**kw) -> None:
    """Emit a structured stage marker on its own line, flushed immediately."""
    print("@@STAGE " + json.dumps(kw, separators=(",", ":")), flush=True)


def log(msg: str) -> None:
    print(f"  {msg}", flush=True)


def _report(stage: str, message: str, pct=None) -> None:
    # forward engine's fine-grained progress as plain log lines
    print(f"    [{stage}] {message}", flush=True)


def _order(n: int, override: str | None) -> list[str]:
    if override:
        seq = [s.strip() for s in override.split(",") if s.strip()]
        bad = [s for s in seq if s not in FORMAT_TEMPLATE]
        if bad:
            raise SystemExit(f"--order values must be one of {list(FORMAT_TEMPLATE)}")
        return [seq[i % len(seq)] for i in range(n)]
    cycle = ["carousel", "video"]
    return [cycle[i % 2] for i in range(n)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--subreddits", default=None, help="Comma-separated subreddit list")
    ap.add_argument("--formats", default="carousel",
                    help="Comma-separated output formats to produce: "
                         "reel (9:16 video), carousel (1:1 post), grouped (one roundup). "
                         "e.g. --formats reel,carousel")
    ap.add_argument("--from-discovery", default=None, metavar="DATE/STAMP",
                    help="Resume from a saved Filter+Rank result (e.g. 2026-06-20/224720): "
                         "skips Scrape + Filter+Rank, reuses that ranked pool.")
    args = ap.parse_args()
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]
    bad = [f for f in formats if f not in VALID_FORMATS]
    if bad:
        raise SystemExit(f"--formats must be from {VALID_FORMATS}, got {bad}")
    if not formats:
        formats = ["carousel"]

    subs = ([s.strip() for s in args.subreddits.split(",") if s.strip()]
            if args.subreddits else DEFAULT_SUBREDDITS)

    templates = load_templates(Path(engine.TEMPLATES_DIR))
    by_name = {t.name: t for t in templates}
    for fmt, name in FORMAT_TEMPLATE.items():
        if name not in by_name:
            marker(stage="discover", status="error", error=f"template {name!r} missing")
            return 2

    from scripts.pipeline import sources as _sources
    from scripts.pipeline import relevance as _relevance
    from scripts.pipeline.discovery_log import save_scrape, save_discovery, DISCOVERY_DIR
    import threading

    if args.from_discovery:
        # ---------- RESUME: reuse a saved Filter+Rank result, skip scrape+rank ----------
        f = DISCOVERY_DIR / f"{args.from_discovery}.json"
        if not f.exists():
            marker(stage="scrape", status="error", error=f"no saved discovery at {args.from_discovery}")
            return 1
        rec = json.loads(f.read_text(encoding="utf-8"))
        pool = rec.get("candidates", [])
        subs = rec.get("subreddits", subs)
        saved = f
        marker(stage="scrape", status="done", scraped=rec.get("scraped_total"),
               deduped=rec.get("scraped_total"), reused=True)
        marker(stage="rank", status="done", kept=len(pool),
               rejected=rec.get("rejected_total", 0),
               scraped=rec.get("scraped_total"), saved=str(saved), reused=True)
        log(f"Reusing saved Filter+Rank {args.from_discovery}: {len(pool)} ranked candidates.")
        if not pool:
            marker(stage="rank", status="error", error="saved pool is empty")
            return 1
    else:
        # ---------- Stage 1a: SCRAPE (raw pool, before filter/rank) ----------
        marker(stage="scrape", status="start", subreddits=subs)
        log(f"Scraping: {', '.join(subs)}")
        try:
            raw = _sources.read_reddit([s.replace("r/", "") for s in subs], _report)
            scraped = _sources._merge_dedup_sort(raw)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            marker(stage="scrape", status="error", error=str(e))
            return 1
        if not scraped:
            marker(stage="scrape", status="error", error="nothing scraped")
            return 1
        save_scrape(scraped, subreddits=subs, source="run_pipeline")
        marker(stage="scrape", status="done", scraped=len(raw), deduped=len(scraped))
        log(f"Scraped {len(raw)} → {len(scraped)} after dedup.")

        # ---------- Stage 1b: FILTER + RANK ----------
        marker(stage="rank", status="start", n=len(scraped))
        try:
            if _relevance.relevance_enabled():
                stop = threading.Event()
                hb = threading.Thread(target=_sources._heartbeat,
                                      args=(_report, stop, "judging relevance…"), daemon=True)
                hb.start()
                try:
                    verdicts = _relevance.judge_relevance(scraped, _report)
                finally:
                    stop.set(); hb.join(timeout=5)
                pool = _sources._apply_relevance(list(scraped), verdicts)
                kept_urls = {c.get("url") for c in pool}
                rejected = []
                for i, c in enumerate(scraped):
                    if c.get("url") in kept_urls:
                        continue
                    v = verdicts.get(f"c{i}", {})
                    c = dict(c); c["relevance"] = float(v.get("relevance", 0))
                    c["relevance_reason"] = str(v.get("reason", "")); c["keep"] = False
                    rejected.append(c)
            else:
                pool, rejected = scraped, []
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            marker(stage="rank", status="error", error=str(e))
            return 1
        if not pool:
            marker(stage="rank", status="error", error="all candidates filtered out")
            return 1
        saved = save_discovery(pool, subreddits=subs, source="run_pipeline",
                               scraped_total=len(scraped), rejected=rejected)
        marker(stage="rank", status="done", kept=len(pool), rejected=len(rejected),
               scraped=len(scraped), saved=str(saved))
        log(f"Ranked: kept {len(pool)} / {len(scraped)}.")

    chosen = pool[: args.top]
    items = [{"i": i + 1, "title": (c.get("title") or "")[:80],
              "url": c.get("url", "")} for i, c in enumerate(chosen)]
    marker(stage="rank", status="picked", count=len(pool),
           top=len(chosen), items=items, formats=formats)
    log(f"Selected top {len(chosen)} of {len(pool)}. Formats: {', '.join(formats)}.")

    # A single batch id ties this run's scrape/rank/enrich/produce records together.
    batch_id = Path(saved).parent.name + "-" + Path(saved).stem  # e.g. 2026-06-20-201340
    from scripts.pipeline.discovery_log import save_batch, save_enrich

    # ---------- Stage 3: ENRICH (format-agnostic: screenshot + media + draft) ----------
    marker(stage="enrich", status="start", n=len(chosen), batch=batch_id)
    enriched: list[dict] = []
    enrich_items: list[dict] = []
    for idx, cand in enumerate(chosen, 1):
        title = (cand.get("title") or "")[:80]
        log(f"[enrich {idx}/{len(chosen)}] {title}")
        try:
            cand["ratio"] = "square"
            engine.enrich(cand, "carousel", _report)
            ok = bool(cand.get("media_path")) or bool(cand.get("screenshot"))
            enrich_items.append({
                "title": cand.get("title", ""), "url": cand.get("url", ""), "fmt": "—",
                "screenshot": cand.get("screenshot"), "media_path": cand.get("media_path"),
                "media_type": cand.get("media_type"), "draft": cand.get("draft"),
                "warnings": cand.get("warnings", []),
            })
            marker(stage="enrich", status="item", i=idx, n=len(chosen), title=title, ok=ok)
            if ok:
                enriched.append(cand)
            else:
                log(f"  ! {title}: no media/screenshot, skipping")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            marker(stage="enrich", status="item", i=idx, n=len(chosen),
                   title=title, ok=False, error=str(e))
    save_enrich(batch_id, items=enrich_items)
    marker(stage="enrich", status="done", enriched=len(enriched), n=len(chosen), batch=batch_id)

    # ---------- Stage 4: PRODUCE ----------
    marker(stage="produce", status="start", n=len(enriched), batch=batch_id, formats=formats)
    produced = []
    produced_dirs = []
    from scripts.pipeline.discovery_log import REPO as _REPO

    # Build the unit-of-work list: each selected format × (per-item or once).
    # reel/carousel = one output per item; grouped = one output for the whole run.
    per_item_fmts = [f for f in formats if f in ("reel", "carousel")]
    units = len(enriched) * len(per_item_fmts) + (1 if "grouped" in formats else 0)
    done_n = 0

    for fmt in per_item_fmts:
        tmpl_name = FORMAT_TEMPLATE["video" if fmt == "reel" else "carousel"]
        tmpl = by_name[tmpl_name]
        engine_fmt = "video" if fmt == "reel" else "carousel"
        for cand in enriched:
            done_n += 1
            title = (cand.get("title") or "")[:80]
            log(f"[produce {done_n}/{units}] [{fmt}] {title}")
            try:
                if fmt == "carousel":
                    cand["ratio"] = "square"
                out_dir = engine.produce(cand, tmpl, engine_fmt, _report)
                out_file = None
                for name in ("final.mp4", "cover.mp4", "cover.png"):
                    p = Path(out_dir) / name
                    if p.exists():
                        out_file = str(p); break
                produced.append(out_file or str(out_dir))
                produced_dirs.append({"dir": str(out_dir), "title": title, "fmt": fmt})
                marker(stage="produce", status="item", i=done_n, n=units,
                       fmt=fmt, title=title, out=str(out_file or out_dir), ok=True)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                marker(stage="produce", status="item", i=done_n, n=units,
                       fmt=fmt, title=title, ok=False, error=str(e))

    if "grouped" in formats:
        done_n += 1
        out_dir = _REPO / "output" / "batch" / batch_id
        log(f"[produce {done_n}/{units}] [grouped] roundup carousel")
        try:
            engine.produce_group(title="Top AI News", members=list(enriched),
                                 out_dir=out_dir, ratio="square", report=_report)
            produced.append(str(out_dir))
            produced_dirs.append({"dir": str(out_dir), "title": "Roundup carousel",
                                  "fmt": "grouped"})
            marker(stage="produce", status="item", i=done_n, n=units, fmt="grouped",
                   title="Roundup carousel", out=str(out_dir), ok=True)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            marker(stage="produce", status="item", i=done_n, n=units, fmt="grouped",
                   title="Roundup carousel", ok=False, error=str(e))

    marker(stage="produce", status="done", produced=len(produced), n=units, batch=batch_id)

    # ---------- Stage 5: DONE — write the batch manifest ----------
    bpath = save_batch(batch_id, subreddits=subs,
                       source=f"run_pipeline:{'+'.join(formats)}",
                       members=produced_dirs)
    marker(stage="done", status="done", produced=len(produced), total=len(chosen),
           batch=batch_id, batch_file=str(bpath))
    log(f"Pipeline complete: {len(produced)} produced. Batch {batch_id}.")
    return 0 if produced else 1


if __name__ == "__main__":
    sys.exit(main())
