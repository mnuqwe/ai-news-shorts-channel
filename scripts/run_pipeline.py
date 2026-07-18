#!/usr/bin/env python3
"""run_pipeline.py — THE single pipeline entry point, emitting STRUCTURED STAGE
MARKERS so a UI (or any consumer) can track stage-by-stage progress.

This is the one orchestrator: the dashboard's Pipeline tab drives it, and the
old grouped-carousel entry point (run_batch.py) is now a thin alias for
`run_pipeline.py --formats grouped`. It runs the same engine as the Autopilot TUI:

    Stage 1a SCRAPE     scrape subreddits (+ optional RSS/X feed) → raw pool
    Stage 1b RANK       LLM niche-relevance (or --theme) judge → ranked pool
    Stage 2  ENRICH     per top-N item: screenshot + media + AI draft
    Stage 3  PRODUCE    per format: 9:16 reel, single carousel, and/or one
                        grouped roundup carousel
    Stage 4  DONE       summary + batch manifest

Output formats are chosen with --formats (any combination of reel,carousel,grouped):
    reel     -> 9:16 narrated video per item     (diy-style template, always 9:16)
    carousel -> single branded post per item     (carousel-static, honors --ratio)
    grouped  -> ONE roundup carousel for the run  (cover + 1 slide/item; honors --ratio)
                writes output/batch/<batch-id>/group_config.yaml — the UI-editable manifest

Alongside normal human log lines, it prints machine-readable markers on their
own line, prefixed with `@@STAGE ` followed by compact JSON, e.g.

    @@STAGE {"stage":"scrape","status":"done","scraped":40,"deduped":39}
    @@STAGE {"stage":"rank","status":"done","kept":12,"rejected":27}
    @@STAGE {"stage":"enrich","status":"item","i":1,"n":3,"title":"...","ok":true}
    @@STAGE {"stage":"produce","status":"item","i":1,"n":3,"fmt":"grouped","out":"/abs/path","ok":true}
    @@STAGE {"stage":"done","status":"done","produced":3,"total":3}

A stage's `status:"done"` is the signal that the next stage may begin; the UI
turns the stage card green and advances. `status:"error"` carries `error`.

Usage:
    .venv/bin/python scripts/run_pipeline.py --formats grouped --top 5
    .venv/bin/python scripts/run_pipeline.py --formats reel,carousel --top 3
    .venv/bin/python scripts/run_pipeline.py --formats grouped --theme "best new AI tools"
    .venv/bin/python scripts/run_pipeline.py --formats grouped --rss --no-reddit
    .venv/bin/python scripts/run_pipeline.py --from-discovery 2026-06-20/224720 --formats grouped
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.llm import cli_model_args
from scripts.pipeline.registry import load_templates
from scripts.pipeline.style import NO_EM_DASH_RULE, strip_em_dashes

# Curated for a visual, wow-factor IG audience (see channel.yaml niche): big AI
# news + launches, visual "look what this can do" demos, and wow-factor tech/science.
# Deliberately NOT builder-heavy (LocalLLaMA/MachineLearning) — that content is
# text-dry and rarely screenshot-worthy for carousels.
DEFAULT_SUBREDDITS = ["r/singularity", "r/OpenAI", "r/artificial",
                      "r/StableDiffusion", "r/aivideos", "r/ChatGPT",
                      "r/Futurology", "r/robotics"]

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


def _generate_title(post_titles: list[str]) -> str:
    """Ask Claude to write a short, punchy carousel cover headline based on
    the posts being featured. Falls back to a generic title on failure.
    (Ported verbatim from run_batch.py so the merged grouped path keeps the
    same proven SEO-first heuristic.)"""
    fallback = f"TOP {len(post_titles)} AI NEWS"
    prompt = (
        "Posts featured in an Instagram carousel:\n\n"
        + "\n".join(f"- {t}" for t in post_titles)
        + "\n\nWrite the carousel COVER headline. Its job is MAXIMUM ENGAGEMENT: "
        "make a smart non-expert stop scrolling and tap. So:\n"
        "- Be bold, clickbaity, curiosity-spiking: big claims, tension, stakes, "
        "FOMO are all fair game AS LONG AS the posts above actually back the "
        "claim (never promise what the stories can't deliver).\n"
        "- Good shapes: 'AI IS OUT OF CONTROL THIS WEEK', 'OPENAI JUST CHANGED "
        "EVERYTHING', 'ROBOTS ARE DOING SURGERY NOW'.\n"
        "- Work in a searchable keyword when it fits naturally ('AI', or the "
        "biggest company/product name above) since Instagram indexes the title, "
        "but engagement beats SEO when they conflict.\n"
        "- Do NOT write a poetic or abstract line (e.g. 'HUMANITY DECODES AND "
        "BUILDS'), vague isn't clickable either.\n"
        + NO_EM_DASH_RULE + "\n"
        "Reply with ONLY a 3-7 word ALL-CAPS headline, no quotes, no preamble, no "
        "explanation, nothing but the headline itself on a single line."
    )

    def _clean(raw: str) -> str:
        lines = [ln.strip().strip('"').strip("*").strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return ""
        cand = lines[-1]
        low = cand.lower()
        bad = ("headline", "all-caps", "all caps", "i'll ", "i will ", "here", "theme")
        if len(cand) > 70 or len(cand.split()) > 9 or any(b in low for b in bad):
            return ""
        return strip_em_dashes(cand.upper())

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=50,
                messages=[{"role": "user", "content": prompt}],
            )
            return _clean(resp.content[0].text) or fallback
        else:
            result = subprocess.run(
                ["claude", "-p", *cli_model_args()], input=prompt,
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0 and result.stdout.strip():
                return _clean(result.stdout) or fallback
    except Exception as e:
        print(f"  [title] AI title generation failed: {e}", flush=True)
    return fallback


def _past_story_urls() -> set[str]:
    """URLs of every story that reached Enrich in ANY previous run — used to
    badge repeats at the review checkpoint (and in the picked-items marker)."""
    urls: set[str] = set()
    from scripts.pipeline.discovery_log import ENRICH_DIR
    try:
        for f in ENRICH_DIR.glob("*.json"):
            try:
                for it in json.loads(f.read_text(encoding="utf-8")).get("items", []):
                    u = (it.get("url") or "").strip()
                    if u:
                        urls.add(u)
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return urls


CHECKPOINT_DIR = REPO / "output" / "checkpoints"


def _review_checkpoint(pool: list[dict], chosen: list[dict], batch_id: str,
                       seen_urls: set[str], timeout_sec: int) -> list[dict] | None:
    """Pause between Filter+Rank and Enrich so the operator can drop or replace
    picked stories (e.g. repeats from a past run) BEFORE any expensive work.

    Protocol (file-based, so the dashboard or a terminal can both answer):
      1. write  output/checkpoints/<batch>.review.json   (picks + alternates)
      2. emit   @@STAGE {"stage":"review","status":"waiting",...}
      3. poll   output/checkpoints/<batch>.decision.json every 2s:
           {"picks": [pool indices]}  -> continue with exactly those stories
           {"proceed": true}          -> continue with the original picks
           {"cancel": true}           -> abort the run
      4. timeout (default 30 min)    -> continue with the original picks

    Returns the final chosen list, or None if the run was cancelled.
    """
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    review_path = CHECKPOINT_DIR / f"{batch_id}.review.json"
    decision_path = CHECKPOINT_DIR / f"{batch_id}.decision.json"
    decision_path.unlink(missing_ok=True)

    def view(i: int, c: dict) -> dict:
        url = (c.get("url") or "").strip()
        return {"pool_index": i, "title": (c.get("title") or "")[:140], "url": url,
                "source": c.get("subreddit") or c.get("source") or "",
                "seen_before": bool(url and url in seen_urls)}

    n = len(chosen)
    payload = {
        "batch_id": batch_id,
        "chosen": [view(i, c) for i, c in enumerate(pool[:n])],
        "alternates": [view(n + j, c) for j, c in enumerate(pool[n:n + 40])],
    }
    review_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    marker(stage="review", status="waiting", n=n, batch=batch_id,
           checkpoint=str(review_path), timeout_sec=timeout_sec)
    log("REVIEW CHECKPOINT: drop/replace stories on the dashboard Pipeline page, or:")
    log(f'  echo \'{{"proceed": true}}\' > {decision_path}')

    decision: dict | None = None
    waited = 0.0
    while timeout_sec <= 0 or waited < timeout_sec:
        if decision_path.exists():
            try:
                parsed = json.loads(decision_path.read_text(encoding="utf-8") or "null")
            except (OSError, ValueError):
                parsed = None   # mid-write; retry next tick
            if isinstance(parsed, dict):
                decision = parsed
                break
        time.sleep(2)
        waited += 2
        if waited % 60 < 2:
            log(f"waiting for review decision… ({int(waited)}s)")

    review_path.unlink(missing_ok=True)
    decision_path.unlink(missing_ok=True)

    # The done marker carries the FINAL item list (same shape as rank's
    # "picked" marker) so the UI's Items panel re-renders to the post-review
    # stories — swapped-in picks must show up before Enrich starts ticking.
    def final_items(cands: list[dict]) -> list[dict]:
        return [{"i": i + 1, "title": (c.get("title") or "")[:80],
                 "url": c.get("url", ""),
                 "seen_before": bool((c.get("url") or "").strip() in seen_urls)}
                for i, c in enumerate(cands)]

    if decision is None:
        marker(stage="review", status="done", kept=n, swapped_in=0, dropped=0,
               timed_out=True, items=final_items(chosen))
        log("review timed out; continuing with the original picks")
        return chosen
    if decision.get("cancel"):
        marker(stage="review", status="error", error="run cancelled at review checkpoint")
        log("run cancelled at review checkpoint")
        return None
    picks = decision.get("picks")
    final: list[dict] = []
    if isinstance(picks, list):
        for i in picks:
            if isinstance(i, int) and 0 <= i < len(pool) and pool[i] not in final:
                final.append(pool[i])
    if not final:   # proceed:true, empty, or malformed picks -> keep originals
        marker(stage="review", status="done", kept=n, swapped_in=0, dropped=0,
               items=final_items(chosen))
        return chosen
    orig_ids = {id(c) for c in chosen}
    final_ids = {id(c) for c in final}
    swapped_in = sum(1 for c in final if id(c) not in orig_ids)
    dropped = sum(1 for c in chosen if id(c) not in final_ids)
    marker(stage="review", status="done", kept=len(final),
           swapped_in=swapped_in, dropped=dropped, items=final_items(final))
    log(f"review applied: {len(final)} stories ({swapped_in} swapped in, {dropped} dropped)")
    return final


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
    ap.add_argument("--ratio", default="portrait",
                    help="Aspect ratio for carousel + grouped outputs: "
                         "portrait|4:5 (1080x1350, Instagram-recommended, default), "
                         "square|1:1 (1080x1080), vertical|9:16 (1080x1920). "
                         "Reels are always 9:16 regardless of this flag.")
    # --- merged from run_batch.py: theme-filtered roundups, RSS, custom cover title ---
    ap.add_argument("--theme", default=None,
                    help="Work backward from an idea: rank the scraped pool by fit to "
                         "THIS topic (e.g. \"top AI usages in game dev\") instead of the "
                         "channel.yaml niche. Becomes the grouped cover title unless "
                         "--title is given.")
    ap.add_argument("--rss", action="store_true",
                    help="Also include the latest X/Twitter + arXiv + HF items from "
                         "data/raw/*.jsonl (run ./scripts/ingest.sh first to refresh it).")
    ap.add_argument("--links", nargs="*", default=None, metavar="URL",
                    help="Scrape these URLs as additional source candidates. Each "
                         "page's title, description, and og:image enter the pool "
                         "alongside Reddit/RSS posts. Example: "
                         "--links https://techcrunch.com/2026/07/story "
                         "https://theverge.com/2026/07/x")
    ap.add_argument("--no-reddit", action="store_true",
                    help="Skip the Reddit scrape (use with --rss for an X-only batch).")
    ap.add_argument("--title", default=None,
                    help="Grouped cover headline override (default: theme, else an "
                         "AI-generated SEO headline).")
    ap.add_argument("--output", type=Path, default=None,
                    help="Output dir for the grouped roundup (default: "
                         "output/batch/<batch_id>). Per-item reel/carousel outputs are "
                         "unaffected.")
    ap.add_argument("--review", action="store_true",
                    help="Pause after Filter+Rank for a story review checkpoint: "
                         "drop or replace picked stories (e.g. repeats from a past "
                         "run) before Enrich/Produce spend any time on them. Answer "
                         "from the dashboard Pipeline page or by writing "
                         "output/checkpoints/<batch>.decision.json.")
    ap.add_argument("--review-timeout", type=int, default=1800, metavar="SEC",
                    help="Seconds to wait at the review checkpoint before "
                         "auto-continuing with the original picks (default 1800; "
                         "0 = wait forever).")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="Accepted for backward compat; currently unused.")
    args = ap.parse_args()
    ratio = (args.ratio or "portrait").strip() or "portrait"
    theme = (args.theme or "").strip() or None
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]
    bad = [f for f in formats if f not in VALID_FORMATS]
    if bad:
        raise SystemExit(f"--formats must be from {VALID_FORMATS}, got {bad}")
    if not formats:
        formats = ["carousel"]

    subs = [] if args.no_reddit else (
        [s.strip() for s in args.subreddits.split(",") if s.strip()]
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
        link_urls = args.links or []
        src_desc = []
        if subs:
            src_desc.append(f"{len(subs)} subreddits")
        if args.rss:
            src_desc.append("X/arXiv/HF feed (data/raw)")
        if link_urls:
            src_desc.append(f"{len(link_urls)} link(s)")
        marker(stage="scrape", status="start", subreddits=subs, rss=bool(args.rss),
               links=link_urls or None)
        log(f"Scraping: {', '.join(src_desc) or 'no sources'}")
        try:
            raw = []
            if subs:
                raw.extend(_sources.read_reddit([s.replace("r/", "") for s in subs], _report))
            if args.rss:
                raw.extend(_sources.read_rss(_report))
            if link_urls:
                raw.extend(_sources.read_links(link_urls, _report))
            scraped = _sources._merge_dedup_sort(raw)
            # Cap before the judge — the RSS archive can hold thousands of rows
            # (mirrors sources.discover()).
            if len(scraped) > _sources.RELEVANCE_JUDGE_CAP:
                log(f"Capping {len(scraped)} → {_sources.RELEVANCE_JUDGE_CAP} by engagement.")
                scraped = scraped[: _sources.RELEVANCE_JUDGE_CAP]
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
        # A theme makes the relevance judge the dominant filter (work-backward-
        # from-an-idea), so it runs even when channel.yaml relevance_filter is off.
        marker(stage="rank", status="start", n=len(scraped), theme=theme)
        try:
            if theme or _relevance.relevance_enabled():
                stop = threading.Event()
                hb_msg = f"judging theme “{theme}”…" if theme else "judging relevance…"
                hb = threading.Thread(target=_sources._heartbeat,
                                      args=(_report, stop, hb_msg), daemon=True)
                hb.start()
                try:
                    verdicts = _relevance.judge_relevance(scraped, _report, theme=theme)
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
    seen_urls = _past_story_urls()
    items = [{"i": i + 1, "title": (c.get("title") or "")[:80],
              "url": c.get("url", ""),
              "seen_before": bool((c.get("url") or "").strip() in seen_urls)}
             for i, c in enumerate(chosen)]
    marker(stage="rank", status="picked", count=len(pool),
           top=len(chosen), items=items, formats=formats)
    log(f"Selected top {len(chosen)} of {len(pool)}. Formats: {', '.join(formats)}.")

    # A single batch id ties this run's scrape/rank/enrich/produce records together.
    batch_id = Path(saved).parent.name + "-" + Path(saved).stem  # e.g. 2026-06-20-201340
    from scripts.pipeline.discovery_log import save_batch, save_enrich

    # ---------- Stage 2.5: REVIEW (optional human checkpoint) ----------
    # Repeats from past runs only become visible once the picks exist; this is
    # the last moment a bad pick is still free to fix (enrich/produce haven't
    # spent anything yet). Marker-driven: the dashboard shows the picks with
    # "seen before" badges and writes the decision file; a terminal user can
    # write it by hand (the log prints the exact command).
    if args.review:
        reviewed = _review_checkpoint(pool, chosen, batch_id, seen_urls,
                                      timeout_sec=args.review_timeout)
        if reviewed is None:
            return 1
        chosen = reviewed

    # ---------- Stage 3: ENRICH (format-agnostic: screenshot + media + draft) ----------
    marker(stage="enrich", status="start", n=len(chosen), batch=batch_id)
    enriched: list[dict] = []
    enrich_items: list[dict] = []
    for idx, cand in enumerate(chosen, 1):
        title = (cand.get("title") or "")[:80]
        log(f"[enrich {idx}/{len(chosen)}] {title}")
        try:
            cand["ratio"] = ratio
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
                    cand["ratio"] = ratio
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
        out_dir = (args.output.resolve() if args.output
                   else _REPO / "output" / "batch" / batch_id)
        # Cover headline precedence: --title > --theme (uppercased) > AI-generated.
        if args.title:
            group_title = args.title
        elif theme:
            group_title = theme.upper()
        else:
            group_title = _generate_title([(e.get("title") or "")[:80] for e in enriched])
        log(f"[produce {done_n}/{units}] [grouped] roundup carousel — “{group_title}”")
        try:
            engine.produce_group(title=group_title, members=list(enriched),
                                 out_dir=out_dir, ratio=ratio, report=_report)
            produced.append(str(out_dir))
            produced_dirs.append({"dir": str(out_dir), "title": group_title,
                                  "fmt": "grouped"})
            marker(stage="produce", status="item", i=done_n, n=units, fmt="grouped",
                   title=group_title, out=str(out_dir), ok=True)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            marker(stage="produce", status="item", i=done_n, n=units, fmt="grouped",
                   title=group_title, ok=False, error=str(e))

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
