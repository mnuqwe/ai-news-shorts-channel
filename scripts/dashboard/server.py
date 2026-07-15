#!/usr/bin/env python3
"""Binary Feed Control Room — a local web UI to run each branch's pipeline
commands, watch live logs, and browse every produced output in one place.

Two branches are served from two git worktrees that share one .venv:

  * feat/autopilot-tui  -> the folder this file lives in (full discover->produce)
  * main                -> a sibling worktree (legacy render-only CLIs)

Run:
    .venv/bin/python scripts/dashboard/server.py
    # then open http://127.0.0.1:8765

Nothing here mutates git state. It only spawns the repo's own scripts as
subprocesses and serves files out of output/, queue/, and posts/.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)

# ---------------------------------------------------------------------------
# Layout: this file is <feat-worktree>/scripts/dashboard/server.py
# ---------------------------------------------------------------------------
FEAT_ROOT = Path(__file__).resolve().parent.parent.parent          # the feat worktree
PARENT = FEAT_ROOT.parent                                          # binary-feed/
MAIN_ROOT = PARENT / "ai-news-main"                                # the main worktree
VENV_PY = FEAT_ROOT / ".venv" / "bin" / "python"
PY = str(VENV_PY if VENV_PY.exists() else "python3")

HERE = Path(__file__).resolve().parent
INDEX_HTML = HERE / "index.html"
PIPELINE_HTML = HERE / "pipeline.html"
DISCOVERY_HTML = HERE / "discovery.html"
SCRAPE_HTML = HERE / "scrape.html"
ENRICH_HTML = HERE / "enrich.html"
PRODUCE_HTML = HERE / "produce.html"
SUMMARY_HTML = HERE / "summary.html"
HISTORY_HTML = HERE / "history.html"
REEL_STUDIO_HTML = HERE / "reel_studio.html"

# ---------------------------------------------------------------------------
# Command catalog — what each branch can run NON-INTERACTIVELY.
# Each command: id, branch, label, group, argv (list), cwd, blurb, and any
# `params` the UI should collect (name/label/type/default/choices).
# argv may contain "{param}" placeholders filled from the POST body.
# ---------------------------------------------------------------------------
def _examples(root: Path) -> list[str]:
    d = root / "examples"
    if not d.exists():
        return []
    return sorted(p.name for p in d.glob("*.yaml"))


def _post_dirs(root: Path) -> list[str]:
    base = root / "posts"
    if not base.exists():
        return []
    out = []
    for date_dir in sorted(base.iterdir()):
        if not date_dir.is_dir() or date_dir.name.startswith("_"):
            continue
        for slug in sorted(date_dir.iterdir()):
            if slug.is_dir():
                out.append(f"posts/{date_dir.name}/{slug.name}")
    return out


def build_catalog() -> list[dict]:
    """Individual, manually-runnable LAYERS. Kept deliberately small: one card
    per layer that a human would test in isolation. The full chained run lives
    on the Pipeline page (run_pipeline.py), not here."""
    cat: list[dict] = []
    ex_feat = _examples(FEAT_ROOT)

    # ---- Layer 1a: Scrape (raw pool, before filter/rank) ----
    cat.append({
        "id": "layer1a-scrape",
        "layer": 1,
        "label": "Layer 1a · Scrape (raw)",
        "branch": "feat/autopilot-tui",
        "blurb": "Live-scrape subreddits into the raw candidate pool — NO filtering "
                 "or ranking yet. Saves the full scrape; browse it on the Scrape page.",
        "argv": [PY, "scripts/run_scrape_rank.py", "--only", "scrape",
                 "--subreddits", "{subs}"],
        "cwd": str(FEAT_ROOT),
        "params": [
            {"name": "subs", "label": "Subreddits (comma-separated)", "type": "text",
             "default": "r/singularity,r/OpenAI,r/artificial,r/StableDiffusion,r/aivideos,r/ChatGPT,r/Futurology,r/robotics"},
        ],
        "watch": None,
    })

    # ---- Layer 1b: Filter + Rank (ranks the latest scrape) ----
    cat.append({
        "id": "layer1b-rank",
        "layer": 1,
        "label": "Layer 1b · Filter + Rank",
        "branch": "feat/autopilot-tui",
        "blurb": "Run the LLM niche-relevance filter on the LATEST scrape: keep "
                 "on-niche posts, drop the rest, rank survivors. Browse on Discovery runs.",
        "argv": [PY, "scripts/run_scrape_rank.py", "--only", "rank"],
        "cwd": str(FEAT_ROOT),
        "params": [],
        "watch": None,
    })

    # ---- Layer 2: Enrich + Produce one item (carousel render) ----
    cat.append({
        "id": "layer2-carousel",
        "layer": 2,
        "label": "Layer 2 · Render a carousel",
        "branch": "feat/autopilot-tui",
        "blurb": "Render a 1:1 Instagram carousel from a ready-made YAML preset "
                 "(no discovery — tests the render path in isolation).",
        "argv": [PY, "scripts/make_carousel.py", "--config", "examples/{example}"],
        "cwd": str(FEAT_ROOT),
        "params": [
            {"name": "example", "label": "Example config", "type": "select",
             "choices": ex_feat, "default": ex_feat[0] if ex_feat else ""},
        ],
        "watch": "output",
    })

    # ---- Layer 3: Render a 9:16 video ----
    cat.append({
        "id": "layer3-video",
        "layer": 3,
        "label": "Layer 3 · Render a 9:16 video",
        "branch": "feat/autopilot-tui",
        "blurb": "Frame a screenshot as a 9:16 short with music (no AI draft). "
                 "Tests the video render path in isolation.",
        "argv": [PY, "scripts/make_simple_video.py", "--config", "examples/{example}"],
        "cwd": str(FEAT_ROOT),
        "params": [
            {"name": "example", "label": "Example config", "type": "select",
             "choices": ex_feat, "default": ex_feat[0] if ex_feat else ""},
        ],
        "watch": "output",
    })

    return cat


# Pipeline stage definitions for the Pipeline page (drives run_pipeline.py).
PIPELINE = {
    "command": {
        "cwd": str(FEAT_ROOT),
        "params": [
            {"name": "top", "label": "How many posts", "type": "number", "default": "3"},
            {"name": "subreddits", "label": "Subreddits (comma-separated)", "type": "text",
             "default": "r/singularity,r/OpenAI,r/artificial,r/StableDiffusion,r/aivideos,r/ChatGPT,r/Futurology,r/robotics"},
            {"name": "formats", "label": "Output formats", "type": "checkboxes",
             "choices": [
                 {"value": "reel", "label": "9:16 Reel (video)"},
                 {"value": "carousel", "label": "Single carousel (post)"},
                 {"value": "grouped", "label": "Grouped roundup carousel"},
             ], "default": ["carousel"]},
            {"name": "title", "label": "Cover title (grouped, optional)", "type": "text",
             "default": ""},
        ],
    },
    "stages": [
        {"key": "scrape", "title": "1 · Scrape",
         "desc": "Live-scrape subreddits into the raw candidate pool (no filtering yet)."},
        {"key": "rank", "title": "2 · Filter + Rank",
         "desc": "LLM niche-relevance: drop off-niche posts, rank survivors, pick top N."},
        {"key": "review", "title": "3 · Review",
         "desc": "Checkpoint: drop repeats / swap in alternates before any rendering. "
                 "Skipped unless enabled."},
        {"key": "enrich", "title": "4 · Enrich",
         "desc": "Per item: capture screenshot, download media, AI-draft the copy."},
        {"key": "produce", "title": "5 · Produce",
         "desc": "Per item: render a 9:16 video or 1:1 carousel."},
        {"key": "done", "title": "6 · Done",
         "desc": "Summary — all produced posts appear in the gallery."},
    ],
}


# ---------------------------------------------------------------------------
# Output indexer — find every produced post across both worktrees.
# ---------------------------------------------------------------------------
MEDIA_EXTS = {".mp4", ".png", ".jpg", ".jpeg", ".webp"}

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _extract_frame(media: Path, dest: Path) -> Path | None:
    """Return a frame image for `media`: the image itself if it's an image, else
    a PNG grabbed from the video via ffmpeg. None if extraction fails."""
    if media.suffix.lower() in IMAGE_EXTS:
        return media if media.exists() else None
    for ss in (1.0, 0.0):
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-ss", f"{ss:.2f}", "-i", str(media),
             "-frames:v", "1", "-q:v", "2", str(dest)],
            capture_output=True, timeout=30,
        )
        if dest.exists() and dest.stat().st_size > 0:
            return dest
    return None


def _rel_to_served(path: Path) -> str | None:
    """Map an absolute path under either worktree to a /media URL the server
    can resolve. Returns None if the path is outside both roots. Appends the
    file's mtime as ?v= so re-rendered assets bust the browser cache."""
    for root, tag in ((FEAT_ROOT, "feat"), (MAIN_ROOT, "main")):
        try:
            rel = path.resolve().relative_to(root.resolve())
            url = f"/media/{tag}/{rel.as_posix()}"
            try:
                url += f"?v={int(path.stat().st_mtime)}"
            except OSError:
                pass
            return url
        except (ValueError, OSError):
            continue
    return None


def _scan_dir_for_posts(base: Path, branch_tag: str, kind: str) -> list[dict]:
    """A 'post' is any leaf dir containing a renderable artifact. We collect the
    dir's videos, images, and known sidecar files (caption.md, metadata.json,
    manifest.json, script.json)."""
    posts: list[dict] = []
    if not base.exists():
        return posts
    for dirpath, _dirs, files in os.walk(base):
        d = Path(dirpath)
        # skip intermediate/hyperframes scaffolding as standalone posts
        # (linkedin/ holds the batch's PDF + post copy, not a post of its own)
        if d.name in ("_intermediates", "hyperframes", "slides", "media", "linkedin"):
            continue
        fileset = set(files)
        media = [f for f in files if Path(f).suffix.lower() in MEDIA_EXTS]
        # Only FINAL renders count as posts. Interstitial source dirs (e.g.
        # output/autopilot/<uuid>/ that hold an enriched screenshot + downloaded
        # media but were never produced into a carousel/video) are NOT posts.
        # A finished post has a final artifact: a render manifest, a final video,
        # or a carousel cover/slide.
        final_markers = {"manifest.json", "group_config.yaml", "final.mp4",
                         "cover.mp4", "cover.png", "reel.mp4"}
        has_final = bool(final_markers & fileset) or any(
            f.startswith(("slide_", "reel_")) and Path(f).suffix.lower() in MEDIA_EXTS
            for f in files
        )
        if not has_final:
            continue
        videos = sorted(f for f in media if f.lower().endswith(".mp4"))
        images = sorted(f for f in media if not f.lower().endswith(".mp4"))

        def url(fn: str) -> str | None:
            return _rel_to_served(d / fn)

        # read small sidecars inline
        sidecars = {}
        for name in ("metadata.json", "manifest.json", "caption.md", "script.json"):
            if name in fileset:
                try:
                    sidecars[name] = (d / name).read_text(encoding="utf-8")[:8000]
                except Exception:
                    pass

        title = d.name
        # prefer a human title from sidecars
        for key in ("metadata.json", "manifest.json", "script.json"):
            if key in sidecars:
                try:
                    obj = json.loads(sidecars[key])
                    title = (obj.get("title")
                             or (obj.get("draft") or {}).get("headline")
                             or (obj.get("script") or {}).get("headline")
                             or obj.get("topic") or title)
                except Exception:
                    pass

        # LinkedIn variant sidecar (PDF document post assembled from the slides)
        li_pdf = next(iter(sorted((d / "linkedin").glob("*.pdf"))), None) \
            if (d / "linkedin").is_dir() else None

        posts.append({
            "id": f"{branch_tag}:{kind}:{d.relative_to(base).as_posix()}",
            "branch_tag": branch_tag,
            "kind": kind,
            "dir": str(d),
            "rel": d.relative_to(base).as_posix(),
            "title": title,
            "mtime": max((os.path.getmtime(d / f) for f in files), default=0),
            "videos": [{"name": v, "url": url(v)} for v in videos],
            "images": [{"name": i, "url": url(i)} for i in images],
            "sidecars": sidecars,
            "linkedin_pdf": _rel_to_served(li_pdf) if li_pdf else None,
        })
    return posts


def _load_batches() -> tuple[list[dict], dict[str, str]]:
    """Return (batch list, dir->batch_id map). batch dir paths are absolute."""
    batches: list[dict] = []
    dir_to_batch: dict[str, str] = {}
    bdir = FEAT_ROOT / "output" / "batches"
    if bdir.exists():
        for f in sorted(bdir.glob("*.json"), reverse=True):
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            batches.append({
                "batch_id": obj.get("batch_id", f.stem),
                "date": obj.get("date"), "time": obj.get("time"),
                "count": obj.get("count", 0),
                "subreddits": obj.get("subreddits", []),
            })
            for m in obj.get("members", []):
                d = str(Path(m["dir"]).resolve())
                dir_to_batch[d] = obj.get("batch_id", f.stem)
    return batches, dir_to_batch


def build_outputs() -> list[dict]:
    posts: list[dict] = []
    # feat worktree
    posts += _scan_dir_for_posts(FEAT_ROOT / "output", "feat", "output")
    posts += _scan_dir_for_posts(FEAT_ROOT / "queue", "feat", "queue")
    # main worktree
    if MAIN_ROOT.exists():
        posts += _scan_dir_for_posts(MAIN_ROOT / "output", "main", "output")
        posts += _scan_dir_for_posts(MAIN_ROOT / "queue", "main", "queue")
    # tag each post with its batch (if any)
    _batches, dir_to_batch = _load_batches()
    for p in posts:
        p["batch_id"] = dir_to_batch.get(str(Path(p["dir"]).resolve()))
    posts.sort(key=lambda p: p["mtime"], reverse=True)
    return posts


# ---------------------------------------------------------------------------
# App + run registry
# ---------------------------------------------------------------------------
app = FastAPI(title="Binary Feed Control Room")
CATALOG = build_catalog()
CATALOG_BY_ID = {c["id"]: c for c in CATALOG}
RUNS: dict[str, dict] = {}   # run_id -> {proc, lines, done, cmd, started}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(INDEX_HTML.read_text(encoding="utf-8"))


@app.get("/pipeline", response_class=HTMLResponse)
def pipeline_page() -> HTMLResponse:
    return HTMLResponse(PIPELINE_HTML.read_text(encoding="utf-8"))


@app.get("/discovery", response_class=HTMLResponse)
def discovery_page() -> HTMLResponse:
    return HTMLResponse(DISCOVERY_HTML.read_text(encoding="utf-8"))


@app.get("/scrape", response_class=HTMLResponse)
def scrape_page() -> HTMLResponse:
    return HTMLResponse(SCRAPE_HTML.read_text(encoding="utf-8"))


@app.get("/enrich", response_class=HTMLResponse)
def enrich_page() -> HTMLResponse:
    return HTMLResponse(ENRICH_HTML.read_text(encoding="utf-8"))


@app.get("/produce", response_class=HTMLResponse)
def produce_page() -> HTMLResponse:
    return HTMLResponse(PRODUCE_HTML.read_text(encoding="utf-8"))


@app.get("/reel-studio", response_class=HTMLResponse)
def reel_studio_page() -> HTMLResponse:
    return HTMLResponse(REEL_STUDIO_HTML.read_text(encoding="utf-8"))


@app.get("/summary", response_class=HTMLResponse)
def summary_page() -> HTMLResponse:
    return HTMLResponse(SUMMARY_HTML.read_text(encoding="utf-8"))


@app.get("/history", response_class=HTMLResponse)
def history_page() -> HTMLResponse:
    return HTMLResponse(HISTORY_HTML.read_text(encoding="utf-8"))


@app.get("/api/commands")
def api_commands() -> JSONResponse:
    return JSONResponse({
        "catalog": CATALOG,
        "feat_root": str(FEAT_ROOT),
        "main_root": str(MAIN_ROOT) if MAIN_ROOT.exists() else None,
        "main_available": MAIN_ROOT.exists(),
    })


@app.get("/api/pipeline")
def api_pipeline() -> JSONResponse:
    return JSONResponse(PIPELINE)


@app.post("/api/pipeline/run")
async def api_pipeline_run(request: Request) -> JSONResponse:
    """Build the pipeline argv from params for the single unified run_pipeline.py.
    All features are reachable: formats (reel/carousel/grouped), theme, rss,
    title, ratio, and from_discovery resume. (A legacy `engine` field in the
    body is tolerated and ignored — there is now one engine.)
    """
    body = await request.json()
    p = body.get("params", {})
    top = str(p.get("top", "3"))
    subs = str(p.get("subreddits", "r/singularity,r/OpenAI,r/artificial,r/StableDiffusion,r/aivideos,r/ChatGPT,r/Futurology,r/robotics"))
    formats = str(p.get("formats", "carousel"))
    from_disc = body.get("from_discovery")

    # Optional theme: rank the scraped pool by fit to a one-off topic
    # ("work backward from an idea") instead of the standing channel niche.
    theme = str(p.get("theme", "") or body.get("theme", "") or "").strip()
    # Optional grouped cover headline override.
    title = str(p.get("title", "") or body.get("title", "") or "").strip()

    # Aspect ratio for carousel/grouped outputs (reels are always 9:16).
    # Default portrait (4:5) — Instagram's recommended feed size.
    ratio = str(p.get("ratio", "") or body.get("ratio", "") or "").strip()
    valid_ratios = {"portrait", "4:5", "square", "1:1", "vertical", "9:16", "story", "reel"}
    if ratio not in valid_ratios:
        ratio = ""  # let the script's own default apply

    rss = bool(body.get("rss")) or str(p.get("rss", "")).lower() in ("1", "true", "on", "yes")
    review = bool(body.get("review")) or str(p.get("review", "")).lower() in ("1", "true", "on", "yes")
    links_raw = body.get("links") or p.get("links", "")
    link_urls: list[str] = []
    if isinstance(links_raw, list):
        link_urls = [u.strip() for u in links_raw if u.strip()]
    elif isinstance(links_raw, str) and links_raw.strip():
        link_urls = [u.strip() for u in links_raw.replace(",", "\n").splitlines() if u.strip()]

    argv = [PY, "scripts/run_pipeline.py", "--top", top,
            "--subreddits", subs, "--formats", formats]
    if review:
        argv.append("--review")
    if link_urls:
        argv += ["--links"] + link_urls
    if ratio:
        argv += ["--ratio", ratio]
    if from_disc:
        argv += ["--from-discovery", from_disc]
    if theme:
        argv += ["--theme", theme]
    if title:
        argv += ["--title", title]
    if rss:
        argv.append("--rss")

    label = f"Pipeline ({formats})"
    if review:
        label += " · review"
    if link_urls:
        label += f" · +{len(link_urls)} link(s)"
    if theme:
        label += f" · theme \"{theme[:40]}\""
    if title:
        label += f" · title \"{title[:40]}\""
    if ratio:
        label += f" · {ratio}"
    if rss:
        label += " + RSS/X"
    if from_disc:
        label += f" · resume {from_disc}"
    return await _spawn(argv, PIPELINE["command"]["cwd"], label=label,
                        branch="feat/autopilot-tui")


# ---------------------------------------------------------------------------
# Review checkpoint — the paused run_pipeline.py writes
# output/checkpoints/<batch>.review.json and polls for <batch>.decision.json.
# These endpoints let the Pipeline page show the picks and answer.
# ---------------------------------------------------------------------------
CHECKPOINT_DIR = FEAT_ROOT / "output" / "checkpoints"


@app.get("/api/pipeline/review")
def api_pipeline_review(batch: str) -> JSONResponse:
    """The pending review checkpoint for a batch (404 once answered/consumed)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", batch or ""):
        return JSONResponse({"error": "bad batch id"}, status_code=400)
    p = CHECKPOINT_DIR / f"{batch}.review.json"
    if not p.exists():
        return JSONResponse({"error": "no pending review"}, status_code=404)
    try:
        return JSONResponse(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        return JSONResponse({"error": f"unreadable checkpoint: {e}"}, status_code=500)


@app.post("/api/pipeline/review")
async def api_pipeline_review_answer(request: Request) -> JSONResponse:
    """Answer a review checkpoint. Body: {batch, picks:[pool indices]} to set
    the final story list, {batch, proceed:true} to keep the original picks, or
    {batch, cancel:true} to abort the run. Written atomically so the polling
    pipeline never reads a half-written file."""
    body = await request.json()
    batch = str(body.get("batch", "") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", batch):
        return JSONResponse({"error": "bad batch id"}, status_code=400)
    if not (CHECKPOINT_DIR / f"{batch}.review.json").exists():
        return JSONResponse({"error": "no pending review for this batch"}, status_code=404)
    decision: dict = {}
    if body.get("cancel"):
        decision = {"cancel": True}
    elif isinstance(body.get("picks"), list):
        picks = [i for i in body["picks"] if isinstance(i, int) and i >= 0]
        if not picks:
            return JSONResponse({"error": "picks must be a non-empty list of "
                                          "pool indices"}, status_code=400)
        decision = {"picks": picks}
    else:
        decision = {"proceed": True}
    try:
        CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CHECKPOINT_DIR / f"{batch}.decision.json.tmp"
        tmp.write_text(json.dumps(decision), encoding="utf-8")
        os.replace(str(tmp), str(CHECKPOINT_DIR / f"{batch}.decision.json"))
    except OSError as e:
        return JSONResponse({"error": f"could not write decision: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "decision": decision})


@app.get("/api/outputs")
def api_outputs() -> JSONResponse:
    return JSONResponse({"posts": build_outputs()})


@app.get("/api/batches")
def api_batches() -> JSONResponse:
    batches, _ = _load_batches()
    return JSONResponse({"batches": batches})


DISCOVERY_DIR = FEAT_ROOT / "output" / "discovery"
SCRAPE_DIR = FEAT_ROOT / "output" / "scrape"
ENRICH_DIR = FEAT_ROOT / "output" / "enrich"


def _index_runs(base: Path) -> dict:
    runs = []
    if base.exists():
        for date_dir in sorted(base.iterdir(), reverse=True):
            if not date_dir.is_dir():
                continue
            for f in sorted(date_dir.glob("*.json"), reverse=True):
                try:
                    obj = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                runs.append({
                    "id": f"{date_dir.name}/{f.stem}",
                    "date": obj.get("date", date_dir.name),
                    "time": obj.get("time", f.stem),
                    "ran_at": obj.get("ran_at"),
                    "source": obj.get("source"),
                    "subreddits": obj.get("subreddits", []),
                    "total": obj.get("total", 0),
                    "scraped_total": obj.get("scraped_total"),
                    "rejected_total": obj.get("rejected_total"),
                    "media_summary": obj.get("media_summary", {}),
                    "by_source": obj.get("by_source", {}),
                })
    dates = sorted({r["date"] for r in runs}, reverse=True)
    return {"runs": runs, "dates": dates}


def _read_run(base: Path, date: str, stamp: str) -> JSONResponse:
    f = (base / date / f"{stamp}.json").resolve()
    try:
        f.relative_to(base.resolve())
    except ValueError:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not f.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(json.loads(f.read_text(encoding="utf-8")))


@app.get("/api/discovery")
def api_discovery_index() -> JSONResponse:
    return JSONResponse(_index_runs(DISCOVERY_DIR))


@app.get("/api/discovery/{date}/{stamp}")
def api_discovery_run(date: str, stamp: str) -> JSONResponse:
    return _read_run(DISCOVERY_DIR, date, stamp)


@app.get("/api/scrape")
def api_scrape_index() -> JSONResponse:
    return JSONResponse(_index_runs(SCRAPE_DIR))


@app.get("/api/scrape/{date}/{stamp}")
def api_scrape_run(date: str, stamp: str) -> JSONResponse:
    return _read_run(SCRAPE_DIR, date, stamp)


@app.get("/api/enrich")
def api_enrich_index() -> JSONResponse:
    """List enrich records (one per pipeline run), keyed by batch id."""
    runs = []
    if ENRICH_DIR.exists():
        for f in sorted(ENRICH_DIR.glob("*.json"), reverse=True):
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            runs.append({"batch_id": obj.get("batch_id", f.stem),
                         "date": obj.get("date"), "time": obj.get("time"),
                         "count": obj.get("count", 0)})
    return JSONResponse({"runs": runs})


@app.get("/api/enrich/{batch_id}")
def api_enrich_run(batch_id: str) -> JSONResponse:
    f = (ENRICH_DIR / f"{batch_id}.json").resolve()
    try:
        f.relative_to(ENRICH_DIR.resolve())
    except ValueError:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not f.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(json.loads(f.read_text(encoding="utf-8")))


# --- asset replace + re-render --------------------------------------------
def _safe_post_dir(rel_dir: str) -> Path | None:
    """Resolve a post dir under the feat worktree's output/ or queue/; guard traversal."""
    d = (FEAT_ROOT / rel_dir).resolve()
    for base in (FEAT_ROOT / "output", FEAT_ROOT / "queue"):
        try:
            d.relative_to(base.resolve())
            return d
        except ValueError:
            continue
    return None


REEL_STUDIO_DIR = FEAT_ROOT / "output" / "reel-studio"
MAX_UPLOAD_BYTES = 300 * 1024 * 1024   # 300 MB cap on Reel Studio uploads

import sys as _sys_rs
if str(FEAT_ROOT / "scripts") not in _sys_rs.path:
    _sys_rs.path.insert(0, str(FEAT_ROOT / "scripts"))
from pipeline import caption as cap


def _new_studio_id() -> str:
    """A unique timestamped id for a new reel-studio folder
    (YYYY-MM-DD-HHMMSS-mmm — the millisecond suffix avoids same-second collisions)."""
    now = time.time()
    return time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"


def _safe_studio_dir(studio_id: str) -> Path | None:
    """Resolve output/reel-studio/<id>/. `id` must be a single path segment (no
    separators, no traversal). Returns the resolved dir or None."""
    sid = str(studio_id or "").strip()
    if not sid or "/" in sid or "\\" in sid or sid in (".", ".."):
        return None
    d = (REEL_STUDIO_DIR / sid).resolve()
    try:
        d.relative_to(REEL_STUDIO_DIR.resolve())
        return d
    except ValueError:
        return None


@app.get("/api/post-detail")
def api_post_detail(dir: str) -> JSONResponse:
    """Source URL + the replaceable assets (screenshot + downloaded media) for one post.
    Also supports grouped batch dirs (have group_config.yaml): exposes cover.png +
    slide_N.* as replaceable assets."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)

    is_grouped = (d / "group_config.yaml").exists()

    source_url = None
    enr = d / "enriched.json"
    if enr.exists():
        try:
            source_url = json.loads(enr.read_text()).get("url")
        except Exception:
            pass

    assets = []
    if is_grouped:
        # grouped batch: expose cover + slides as replaceable
        for f in sorted(d.iterdir()):
            if f.is_file() and (f.name == "cover.png" or f.name.startswith("slide_")):
                assets.append({"name": f.name, "url": _rel_to_served(f),
                               "size": f.stat().st_size})
    else:
        # single post: screenshot + media/ files
        for cand in ["screenshot.png", *[f"media/{p.name}" for p in (d / "media").glob("*")
                                         if p.is_file()]]:
            ap = d / cand
            if ap.exists():
                assets.append({"name": cand, "url": _rel_to_served(ap),
                               "size": ap.stat().st_size})

    can_rerender = is_grouped or (d / "enriched.json").exists()
    return JSONResponse({"dir": dir, "source_url": source_url,
                         "assets": assets, "can_rerender": can_rerender,
                         "is_grouped": is_grouped})


@app.post("/api/replace-asset")
async def api_replace_asset(dir: str = Form(...), asset: str = Form(...),
                            file: UploadFile = File(...)) -> JSONResponse:
    """Overwrite one asset (screenshot.png, media/<file>, cover.png, slide_N.*).

    Special case — replacing cover.png on a grouped batch: the renderer always
    regenerates cover.png from the first slide's media, so a plain overwrite gets
    clobbered on re-render. Instead we save the upload as cover_custom.png and set
    `cover_media:` in group_config.yaml so the next render uses it."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "bad dir"}, status_code=400)

    is_grouped = (d / "group_config.yaml").exists()
    if is_grouped and asset == "cover.png":
        data = await file.read()
        custom = d / "cover_custom.png"
        custom.write_bytes(data)
        # point the manifest at it so re-render honors the custom cover
        try:
            import yaml
            cfg_path = d / "group_config.yaml"
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            cfg["cover_media"] = str(custom)
            cfg_path.write_text(yaml.dump(cfg, default_flow_style=False, allow_unicode=True),
                                encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"saved image but failed to update config: {e}"},
                                status_code=500)
        # also overwrite the visible cover.png now so the gallery updates immediately
        (d / "cover.png").write_bytes(data)
        return JSONResponse({"ok": True, "asset": "cover.png", "bytes": len(data),
                             "note": "custom cover set; will persist across re-renders"})

    # Replacing a grouped slide (slide_N.*): the user wants to swap the PHOTO/VIDEO
    # inside the card and KEEP the title + body + branding rendered on top. So we
    # treat the upload as new SOURCE MEDIA: save it and repoint slides[pos].media at
    # it. Re-render then composites the text overlay back over the new media.
    # slide_2 -> slides[0], slide_3 -> slides[1], ... (slide_1 is the cover).
    import re as _re
    m = _re.match(r"slide_(\d+)\.", asset)
    if is_grouped and m:
        slide_n = int(m.group(1))
        pos = slide_n - 2
        data = await file.read()
        try:
            import yaml
            cfg_path = d / "group_config.yaml"
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            slides = cfg.get("slides") or []
            if pos < 0 or pos >= len(slides):
                return JSONResponse({"error": f"no slide at position {slide_n}"}, status_code=400)
            # Save under media/ — NOT the batch root, where the renderer's
            # stale-output sweep (slide_*.*) would delete it after the render.
            media_dir = d / "media"
            media_dir.mkdir(exist_ok=True)
            up_suffix = Path(file.filename or "").suffix or Path(asset).suffix
            new_media = media_dir / f"slide_{slide_n}_replacement{up_suffix}"
            new_media.write_bytes(data)
            slides[pos]["media"] = str(new_media)
            slides[pos].pop("rendered", None)   # drop any stale verbatim pin
            cfg_path.write_text(yaml.dump(cfg, default_flow_style=False, allow_unicode=True),
                                encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"saved media but failed to update config: {e}"},
                                status_code=500)
        return JSONResponse({"ok": True, "asset": asset, "bytes": len(data),
                             "note": "slide media swapped; re-render to composite text over it"})

    target = (d / asset).resolve()
    try:
        target.relative_to(d.resolve())          # asset must stay inside the post dir
    except ValueError:
        return JSONResponse({"error": "bad asset path"}, status_code=400)
    if not target.exists():
        return JSONResponse({"error": "no such asset to replace"}, status_code=404)
    data = await file.read()
    target.write_bytes(data)
    return JSONResponse({"ok": True, "asset": asset, "bytes": len(data)})


@app.post("/api/rerender")
async def api_rerender(request: Request) -> JSONResponse:
    """Re-render a post from its (now-updated) assets.
    Grouped batches (group_config.yaml present) -> make_grouped_carousel.py.
    Single posts (enriched.json present) -> scripts/rerender.py."""
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d:
        return JSONResponse({"error": "bad dir"}, status_code=400)

    # Reject if a re-render for THIS dir is already running. Two renders sharing
    # the same output/_work dir corrupt each other's intermediate files.
    target_key = str(d.resolve())
    for rec in RUNS.values():
        if not rec.get("done") and rec.get("target_dir") == target_key:
            return JSONResponse(
                {"error": "a re-render for this post is already running; wait for it to finish"},
                status_code=409)

    if (d / "group_config.yaml").exists():
        cfg_path = d / "group_config.yaml"
        # Optional aspect-ratio change: persist it into the manifest so the
        # renderer (which reads ratio from the config) picks it up — and so the
        # editor reflects the new ratio next time. We write the manifest rather
        # than pass --ratio because make_grouped_carousel ignores `--ratio square`
        # (it's the flag default and falls back to the config value).
        ratio = str(body.get("ratio", "") or "").strip()
        valid_ratios = {"portrait", "4:5", "square", "1:1", "vertical", "9:16", "story", "reel"}
        if ratio and ratio in valid_ratios:
            try:
                import yaml
                cfg_data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
                if (cfg_data.get("ratio") or "square") != ratio:
                    cfg_data["ratio"] = ratio
                    cfg_path.write_text(
                        yaml.dump(cfg_data, default_flow_style=False,
                                  allow_unicode=True, sort_keys=False),
                        encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                return JSONResponse({"error": f"could not set ratio: {e}"}, status_code=500)
        argv = [PY, "scripts/make_grouped_carousel.py", "--config", str(cfg_path)]
        label = f"Re-render grouped {d.name}"
        if ratio in valid_ratios and ratio:
            label += f" · {ratio}"
    else:
        rel = str(d.relative_to(FEAT_ROOT.resolve()))
        argv = [PY, "scripts/rerender.py", "--dir", rel]
        if body.get("format"):
            argv += ["--format", body["format"]]
        label = f"Re-render {d.name}"
    return await _spawn(argv, str(FEAT_ROOT), label=label,
                        branch="feat/autopilot-tui", target_dir=target_key)


def _caption_file(d: Path, platform: str) -> Path:
    """Where a platform's post copy lives inside a batch dir."""
    return (d / "linkedin" / "post.md") if platform == "linkedin" else (d / "caption.md")


@app.get("/api/caption")
def api_get_caption(dir: str, platform: str = "instagram") -> JSONResponse:
    """Return the current caption text for a post (empty string if none).
    platform=linkedin reads linkedin/post.md instead of caption.md."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cap = _caption_file(d, platform)
    return JSONResponse({"caption": cap.read_text(encoding="utf-8") if cap.exists() else ""})


@app.post("/api/generate-caption")
async def api_generate_caption(request: Request) -> JSONResponse:
    """(Re)generate a platform's caption for a grouped batch from its
    group_config.yaml slides, write the file, and return the text.
    platform=linkedin also assembles the slides into the LinkedIn PDF."""
    import sys as _sys
    if str(FEAT_ROOT / "scripts") not in _sys.path:
        _sys.path.insert(0, str(FEAT_ROOT / "scripts"))
    body = await request.json()
    platform = body.get("platform", "instagram")
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "only grouped carousels have captions"}, status_code=400)
    try:
        import yaml
        from pipeline.caption import write_caption_md
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        title = cfg.get("title", "Top AI News")
        slides = [{"title": s.get("title", ""), "body": s.get("body")}
                  for s in (cfg.get("slides") or [])]
        cap_path = write_caption_md(d, title, slides, platform=platform)
        pdf_url = None
        if platform == "linkedin":
            import asyncio
            from pipeline.linkedin_pdf import build_linkedin_pdf
            # Playwright's sync API can't run on the event-loop thread —
            # dispatch the PDF build to a worker thread.
            pdf = await asyncio.to_thread(build_linkedin_pdf, d, title)
            if pdf:
                pdf_url = _rel_to_served(pdf)
        return JSONResponse({"ok": True,
                             "caption": cap_path.read_text(encoding="utf-8"),
                             "pdf": pdf_url})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"caption generation failed: {e}"}, status_code=500)


@app.post("/api/generate-cover")
async def api_generate_cover(request: Request) -> JSONResponse:
    """Generate a cover title + subheading for a grouped carousel from its
    slides, optionally steered by free-text `guidance` describing the tone the
    user wants. Returns {title, hook} WITHOUT saving — the UI fills the fields
    so the user can review/edit, then Save & re-render as usual."""
    import sys as _sys
    if str(FEAT_ROOT / "scripts") not in _sys.path:
        _sys.path.insert(0, str(FEAT_ROOT / "scripts"))
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "only grouped carousels have a cover"}, status_code=400)
    guidance = str(body.get("guidance", "") or "").strip()
    try:
        import yaml
        from pipeline.caption import generate_cover
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = [{"title": s.get("title", ""), "body": s.get("body")}
                  for s in (cfg.get("slides") or [])]
        if not slides:
            return JSONResponse({"error": "no slides to summarize"}, status_code=400)
        cover = generate_cover(slides, guidance or None)
        if not cover.get("title") and not cover.get("subtitle"):
            return JSONResponse({"error": "AI returned nothing — try again"}, status_code=502)
        return JSONResponse({"ok": True, "title": cover.get("title", ""),
                             "hook": cover.get("subtitle", "")})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"cover generation failed: {e}"}, status_code=500)


@app.post("/api/generate-slide")
async def api_generate_slide(request: Request) -> JSONResponse:
    """Rewrite ONE slide's heading + body for a grouped carousel, using its
    current text plus the cover title + sibling headings for context, optionally
    steered by free-text `guidance`. Body: {dir, index, guidance}. `index` is
    0-based into the `slides:` list (slide_2 = index 0). Returns {title, body}
    WITHOUT saving — the UI fills the fields so the user can review/edit, then
    Save & re-render as usual."""
    import sys as _sys
    if str(FEAT_ROOT / "scripts") not in _sys.path:
        _sys.path.insert(0, str(FEAT_ROOT / "scripts"))
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    try:
        idx = int(body.get("index"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "index must be an integer"}, status_code=400)
    guidance = str(body.get("guidance", "") or "").strip()
    try:
        import yaml
        from pipeline.caption import generate_slide
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = cfg.get("slides") or []
        if idx < 0 or idx >= len(slides):
            return JSONResponse({"error": f"no slide at index {idx}"}, status_code=400)
        siblings = [s.get("title", "") for i, s in enumerate(slides) if i != idx]
        out = generate_slide(slides[idx], cover_title=cfg.get("title", ""),
                             siblings=siblings, guidance=guidance or None)
        if not out.get("title") and not out.get("body"):
            return JSONResponse({"error": "AI returned nothing — try again"}, status_code=502)
        return JSONResponse({"ok": True, "title": out.get("title", ""),
                             "body": out.get("body", "")})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"slide generation failed: {e}"}, status_code=500)


@app.post("/api/generate-reel-text")
async def api_generate_reel_text(request: Request) -> JSONResponse:
    """Pre-fill a LIGHTER, reel-optimized heading + body for ONE slide of a
    grouped carousel, optionally steered by free-text `guidance`. Body:
    {dir, index, guidance}. `index` is 0-based into `slides:` (slide_2 = 0).
    Returns {title, body} WITHOUT saving — the Export-to-reel panel fills the
    fields so the user can tweak, then render."""
    import sys as _sys
    if str(FEAT_ROOT / "scripts") not in _sys.path:
        _sys.path.insert(0, str(FEAT_ROOT / "scripts"))
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    try:
        idx = int(body.get("index"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "index must be an integer"}, status_code=400)
    guidance = str(body.get("guidance", "") or "").strip()
    try:
        import yaml
        from pipeline.caption import generate_reel
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = cfg.get("slides") or []
        if idx < 0 or idx >= len(slides):
            return JSONResponse({"error": f"no slide at index {idx}"}, status_code=400)
        out = generate_reel(slides[idx], guidance or None)
        if not out.get("title") and not out.get("body"):
            return JSONResponse({"error": "AI returned nothing — try again"}, status_code=502)
        return JSONResponse({"ok": True, "title": out.get("title", ""),
                             "body": out.get("body", "")})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"reel text generation failed: {e}"}, status_code=500)


def _slugify(text: str, fallback: str) -> str:
    """A short filename-safe slug from a title (e.g. 'Atoms, moved' -> 'atoms-moved')."""
    import re as _re
    slug = _re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    slug = "-".join(slug.split("-")[:5])   # cap at ~5 words
    return slug or fallback


@app.post("/api/export-reel")
async def api_export_reel(request: Request) -> JSONResponse:
    """Export ONE slide of a grouped carousel as a 9:16 reel video.

    Body: {dir, index, title, body, category?, ratio?}. `index` is 0-based into
    `slides:` (slide_2 = 0). Renders via scripts/make_reel.py into
    <batch>/reels/reel_<n>_<slug>.mp4 — reusing the slide's SOURCE media and the
    (possibly user-edited) reel-optimized text. Streams like other renders."""
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "bad dir"}, status_code=400)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    try:
        idx = int(body.get("index"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "index must be an integer"}, status_code=400)

    try:
        import yaml
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = cfg.get("slides") or []
        if idx < 0 or idx >= len(slides):
            return JSONResponse({"error": f"no slide at index {idx}"}, status_code=400)
        slide = slides[idx]

        # Resolve the slide's SOURCE media (what the card shows) relative to the
        # batch dir, same as make_grouped_carousel does.
        media_ref = slide.get("media") or ""
        media = Path(media_ref)
        if not media.is_absolute():
            media = (d / media_ref).resolve()
        if not media.exists():
            return JSONResponse({"error": f"slide media not found: {media_ref}"}, status_code=400)

        title = str(body.get("title") or slide.get("title") or "").strip()
        reel_body = str(body.get("body") or "").strip()
        if not reel_body:
            b = slide.get("body")
            reel_body = " ".join(b) if isinstance(b, list) else str(b or "")
        category = str(body.get("category") or slide.get("category") or "").strip()
        fit = str(slide.get("fit") or "auto").strip() or "auto"

        ratio = str(body.get("ratio", "") or "vertical").strip()
        valid_ratios = {"vertical", "9:16", "story", "reel", "portrait", "4:5", "square", "1:1"}
        if ratio not in valid_ratios:
            ratio = "vertical"

        music_ref = cfg.get("music")
        music = None
        if music_ref:
            mp = Path(music_ref)
            music = mp if mp.is_absolute() else (d / music_ref).resolve()

        slide_n = idx + 2   # slide_1 is the cover
        slug = _slugify(title, f"slide{slide_n}")
        out_path = d / "reels" / f"reel_{slide_n}_{slug}.mp4"
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"could not prepare reel: {e}"}, status_code=500)

    # Reject a second concurrent render for the same output file.
    target_key = str(out_path.resolve())
    for rec in RUNS.values():
        if not rec.get("done") and rec.get("target_dir") == target_key:
            return JSONResponse(
                {"error": "this reel is already rendering; wait for it to finish"},
                status_code=409)

    # Optional explicit duration (seconds). Reels can exceed the 30s carousel cap
    # — e.g. exporting a full 45s clip. Omit to let make_reel use the clip's own
    # full length (video) or a short hold (image).
    duration = body.get("duration")
    dur_arg = None
    if duration not in (None, "", 0, "0"):
        try:
            dur_arg = max(2, min(900, int(round(float(duration)))))
        except (TypeError, ValueError):
            return JSONResponse({"error": "duration must be a number of seconds"}, status_code=400)

    argv = [PY, "scripts/make_reel.py",
            "--media", str(media), "--title", title, "--body", reel_body,
            "--category", category, "--ratio", ratio, "--fit", fit,
            "--output", str(out_path)]
    if dur_arg:
        argv += ["--duration", str(dur_arg)]
    if music and music.exists():
        argv += ["--music", str(music)]
    return await _spawn(argv, str(FEAT_ROOT), label=f"Export reel · slide {slide_n}",
                        branch="feat/autopilot-tui", target_dir=target_key)


@app.post("/api/reel-studio/upload")
async def api_reel_studio_upload(file: UploadFile = File(...)) -> JSONResponse:
    """Save an uploaded video/image to output/reel-studio/<id>/media.<ext>,
    extract a frame, and auto-generate a reel heading + subheading from it."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (VIDEO_EXTS | IMAGE_EXTS):
        return JSONResponse({"error": f"unsupported file type: {ext or '?'}"}, status_code=400)
    sid = _new_studio_id()
    d = REEL_STUDIO_DIR / sid
    d.mkdir(parents=True, exist_ok=True)
    media = d / f"media{ext}"
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        import shutil as _shutil
        _shutil.rmtree(d, ignore_errors=True)
        return JSONResponse(
            {"error": f"file too large (max {MAX_UPLOAD_BYTES // (1024*1024)} MB)"},
            status_code=413)
    media.write_bytes(data)

    # frame_orig.png is the FULL, UNCROPPED frame — dedicated to the crop modal so
    # a later re-crop always starts from the whole picture, never a prior crop.
    # frame.png tracks the CURRENT active media (cropped or not) and feeds
    # auto-text generation. Both start out identical.
    frame_orig = _extract_frame(media, d / "frame_orig.png")
    frame = None
    if frame_orig:
        import shutil as _shutil
        frame = d / "frame.png"
        _shutil.copyfile(frame_orig, frame)
    fields = {}
    try:
        if frame:
            fields = cap.generate_reel_text_from_media(frame, topic=None) or {}
    except Exception:  # noqa: BLE001 — auto-gen is best-effort
        fields = {}

    return JSONResponse({
        "id": sid,
        "media_url": _rel_to_served(media),
        "frame_url": _rel_to_served(frame_orig) if frame_orig else None,
        "is_video": ext in VIDEO_EXTS,
        "title": fields.get("title", ""),
        "body": fields.get("body", ""),
    })


@app.post("/api/reel-studio/download")
async def api_reel_studio_download(request: Request) -> JSONResponse:
    """Download a video from a URL (Instagram, YouTube, X, TikTok, etc.) via yt-dlp,
    save it as media.mp4 in a new reel-studio folder, extract a frame, auto-generate
    heading + subheading, and return the same shape as /upload. Uses Safari cookies
    for Instagram access. Body: {url}."""
    body = await request.json()
    url = str(body.get("url", "") or "").strip()
    if not url or not url.startswith("http"):
        return JSONResponse({"error": "provide a valid URL"}, status_code=400)

    sid = _new_studio_id()
    d = REEL_STUDIO_DIR / sid
    d.mkdir(parents=True, exist_ok=True)
    media = d / "media.mp4"

    # Download with yt-dlp: best video+audio merged to mp4, Safari cookies for IG.
    cmd = [
        "yt-dlp", "--no-update",
        "--cookies-from-browser", "safari",
        "-f", "bv*+ba/b",               # best video + best audio, fallback to best
        "--merge-output-format", "mp4",
        "-o", str(media),
        "--no-playlist",                 # single video only
        "--max-filesize", f"{MAX_UPLOAD_BYTES}",
        url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        import shutil as _shutil
        _shutil.rmtree(d, ignore_errors=True)
        return JSONResponse({"error": "download timed out (120s)"}, status_code=504)

    if result.returncode != 0 or not media.exists():
        err = (result.stderr or result.stdout or "")[-300:]
        import shutil as _shutil
        _shutil.rmtree(d, ignore_errors=True)
        return JSONResponse({"error": f"download failed: {err}"}, status_code=502)

    # Frame + auto-gen (same as upload)
    frame_orig = _extract_frame(media, d / "frame_orig.png")
    frame = None
    if frame_orig:
        import shutil as _shutil
        frame = d / "frame.png"
        _shutil.copyfile(frame_orig, frame)
    fields = {}
    try:
        # Use the IG post description as a topic line if available (yt-dlp title)
        topic = None
        try:
            import json as _json
            info_cmd = ["yt-dlp", "--no-update", "--cookies-from-browser", "safari",
                        "--dump-json", "--no-download", url]
            info_r = subprocess.run(info_cmd, capture_output=True, text=True, timeout=30)
            if info_r.returncode == 0:
                info = _json.loads(info_r.stdout)
                desc = info.get("description") or info.get("title") or ""
                if desc and len(desc) > 10:
                    topic = desc[:200]
        except Exception:  # noqa: BLE001
            pass
        if frame:
            fields = cap.generate_reel_text_from_media(frame, topic=topic) or {}
    except Exception:  # noqa: BLE001
        fields = {}

    return JSONResponse({
        "id": sid,
        "media_url": _rel_to_served(media),
        "frame_url": _rel_to_served(frame_orig) if frame_orig else None,
        "is_video": True,
        "title": fields.get("title", ""),
        "body": fields.get("body", ""),
    })


def _probe_wh(media: Path) -> tuple[int, int] | None:
    """Pixel (width, height) of a media file via ffprobe; None if unknown."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(media)],
            capture_output=True, text=True, timeout=15,
        )
        w, h = out.stdout.strip().split("x")
        return int(w), int(h)
    except Exception:  # noqa: BLE001
        return None


@app.post("/api/reel-studio/crop")
async def api_reel_studio_crop(request: Request) -> JSONResponse:
    """Crop the uploaded media to a rectangle and use the crop as the reel media.

    Body: {id, x, y, w, h} where x/y/w/h are FRACTIONS (0..1) of the source
    width/height (the rectangle the user drew in the browser). We ffmpeg-crop the
    original `media.*` (never destroying it) into `media_cropped.<ext>`, refresh
    the analysis frame, and return the new preview URL. `w<=0` (or a near-full
    rect) resets the crop by removing the cropped file. The render endpoint then
    prefers `media_cropped.*` when present.
    """
    body = await request.json()
    d = _safe_studio_dir(body.get("id", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    src = next((p for p in sorted(d.glob("media.*"))), None)
    if not src:
        return JSONResponse({"error": "no uploaded media"}, status_code=400)

    # existing cropped output(s) for this studio (regardless of ext)
    def _cropped_paths() -> list[Path]:
        return [p for p in d.glob("media_cropped.*")]

    try:
        x = float(body.get("x", 0)); y = float(body.get("y", 0))
        w = float(body.get("w", 0)); h = float(body.get("h", 0))
    except (TypeError, ValueError):
        return JSONResponse({"error": "x/y/w/h must be numbers (0..1 fractions)"}, status_code=400)

    # Reset: no/empty rect, or a rect that covers ~the whole frame → drop the crop.
    if w <= 0.01 or h <= 0.01 or (w >= 0.99 and h >= 0.99 and x <= 0.01 and y <= 0.01):
        for p in _cropped_paths():
            p.unlink(missing_ok=True)
        (d / "frame.png").unlink(missing_ok=True)
        _extract_frame(src, d / "frame.png")
        return JSONResponse({"ok": True, "cropped": False,
                             "media_url": _rel_to_served(src),
                             "frame_url": _rel_to_served(d / "frame_orig.png"),
                             "is_video": src.suffix.lower() in VIDEO_EXTS,
                             "note": "crop cleared — using the full media"})

    dims = _probe_wh(src)
    if not dims:
        return JSONResponse({"error": "could not read media dimensions"}, status_code=500)
    W, H = dims
    # clamp the fractional rect into [0,1] and convert to even pixel geometry
    x = min(max(x, 0.0), 1.0); y = min(max(y, 0.0), 1.0)
    w = min(w, 1.0 - x); h = min(h, 1.0 - y)
    cw = max(2, int(round(w * W)) & ~1)      # even dims for yuv420p
    ch = max(2, int(round(h * H)) & ~1)
    cx = min(int(round(x * W)) & ~1, W - cw)
    cy = min(int(round(y * H)) & ~1, H - ch)

    for p in _cropped_paths():               # clear any prior crop first
        p.unlink(missing_ok=True)
    out = d / f"media_cropped{src.suffix.lower()}"
    is_video = src.suffix.lower() in VIDEO_EXTS
    if is_video:
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
               "-vf", f"crop={cw}:{ch}:{cx}:{cy}",
               "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
               "-c:a", "copy", str(out)]
    else:
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
               "-vf", f"crop={cw}:{ch}:{cx}:{cy}", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return JSONResponse({"error": f"crop failed: {(r.stderr or '')[-300:]}"}, status_code=500)

    # refresh the CURRENT-media analysis frame (used for auto-text); frame_orig.png
    # (the full uncropped frame, used by the crop modal) is untouched, so a later
    # re-crop still starts from the whole picture.
    (d / "frame.png").unlink(missing_ok=True)
    _extract_frame(out, d / "frame.png")
    return JSONResponse({"ok": True, "cropped": True,
                         "media_url": _rel_to_served(out),
                         "frame_url": _rel_to_served(d / "frame_orig.png"),
                         "is_video": is_video,
                         "crop_px": {"x": cx, "y": cy, "w": cw, "h": ch},
                         "note": f"cropped to {cw}x{ch}"})


@app.post("/api/reel-studio/regenerate")
async def api_reel_studio_regenerate(request: Request) -> JSONResponse:
    """Re-generate the reel heading + subheading from the saved frame, grounded by
    a topic line. Body: {id, topic}. Returns {title, body} (does not save)."""
    body = await request.json()
    d = _safe_studio_dir(body.get("id", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    frame = d / "frame.png"
    if not frame.exists():
        # image-only uploads keep the media as their own frame
        frame = next((p for p in d.glob("media.*")), frame)
    topic = str(body.get("topic", "") or "").strip()
    try:
        fields = cap.generate_reel_text_from_media(frame, topic=topic or None) or {}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"generation failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "title": fields.get("title", ""),
                         "body": fields.get("body", "")})


@app.get("/api/reel-studio/caption")
def api_reel_studio_caption(id: str) -> JSONResponse:
    """Return the SEO caption written next to a rendered studio reel."""
    d = _safe_studio_dir(id)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cap_file = d / "reel.caption.md"
    return JSONResponse({"caption": cap_file.read_text(encoding="utf-8") if cap_file.exists() else ""})


@app.post("/api/reel-studio/render")
async def api_reel_studio_render(request: Request) -> JSONResponse:
    """Render the uploaded media into a 9:16 reel via make_reel.py. Body:
    {id, title, body, duration?}. Writes reel.mp4 + reel.caption.md into the
    studio dir; streamed via the run registry like other renders."""
    body = await request.json()
    d = _safe_studio_dir(body.get("id", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    # Prefer a cropped version if the user cropped the media; else the original.
    media = next((p for p in sorted(d.glob("media_cropped.*"))), None) \
        or next((p for p in sorted(d.glob("media.*"))), None)
    if not media:
        return JSONResponse({"error": "no uploaded media"}, status_code=400)

    out_path = d / "reel.mp4"
    target_key = str(out_path.resolve())
    for rec in RUNS.values():
        if not rec.get("done") and rec.get("target_dir") == target_key:
            return JSONResponse(
                {"error": "this reel is already rendering; wait for it to finish"},
                status_code=409)

    title = str(body.get("title") or media.stem).strip()
    reel_body = str(body.get("body") or "").strip()
    duration = body.get("duration")
    dur_arg = None
    if duration not in (None, "", 0, "0"):
        try:
            dur_arg = max(2, min(900, int(round(float(duration)))))
        except (TypeError, ValueError):
            return JSONResponse({"error": "duration must be a number of seconds"}, status_code=400)

    argv = [PY, "scripts/make_reel.py",
            "--media", str(media), "--title", title, "--body", reel_body,
            "--output", str(out_path)]
    if dur_arg:
        argv += ["--duration", str(dur_arg)]
    return await _spawn(argv, str(FEAT_ROOT), label=f"Reel Studio · {d.name}",
                        branch="feat/autopilot-tui", target_dir=target_key)


@app.get("/api/reel-caption")
def api_reel_caption(dir: str, file: str) -> JSONResponse:
    """Return the SEO caption generated alongside a reel. `dir` is the batch dir,
    `file` is the reel's mp4 name (e.g. reel_2_foo.mp4); the caption lives next to
    it as reel_2_foo.caption.md. Empty string if not generated yet."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    name = Path(file).name              # strip any path components
    if not name.startswith("reel_") or not name.endswith(".mp4"):
        return JSONResponse({"error": "not a reel file"}, status_code=400)
    cap = (d / "reels" / name).with_suffix(".caption.md")
    try:
        cap.resolve().relative_to((d / "reels").resolve())   # containment guard
    except ValueError:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return JSONResponse({"caption": cap.read_text(encoding="utf-8") if cap.exists() else ""})


# Categories the carousel template recognizes (gradient kicker labels).
SLIDE_CATEGORIES = [
    "AI NEWS", "AI SERIES", "RESEARCH", "OPEN SOURCE",
    "TOOLS", "STARTUP", "REDDIT DISCUSSION", "PRODUCT LAUNCH",
]


def _body_to_text(body) -> str:
    """group_config body may be a string or a list of lines — present as one string."""
    if isinstance(body, list):
        return " ".join(str(b) for b in body)
    return str(body or "")


@app.get("/api/slide-text")
def api_get_slide_text(dir: str) -> JSONResponse:
    """Return the editable text of a grouped carousel: cover title + each slide's
    title/body/category, for editing in the UI."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    try:
        import yaml
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"could not read config: {e}"}, status_code=500)
    slides = []
    for s in (cfg.get("slides") or []):
        # Flag video slides so the UI can offer "Export to reel" (reels are video
        # only), and surface the clip's full length so the reel-duration field
        # can default to it (a reel may run longer than the 30s carousel cap).
        media_ref = s.get("media") or ""
        mp = Path(media_ref)
        if not mp.is_absolute():
            mp = (d / media_ref)
        is_vid = mp.suffix.lower() in {".mp4", ".mov", ".webm", ".m4v"}
        vid_dur = None
        if is_vid and mp.exists():
            try:
                import sys as _sys
                if str(FEAT_ROOT / "scripts") not in _sys.path:
                    _sys.path.insert(0, str(FEAT_ROOT / "scripts"))
                from make_grouped_carousel import _media_duration
                dd = _media_duration(mp)
                vid_dur = round(dd) if dd else None
            except Exception:  # noqa: BLE001
                vid_dur = None
        slides.append({"title": s.get("title", ""),
                       "body": _body_to_text(s.get("body")),
                       "category": (s.get("category") or "").strip(),
                       "is_video": is_vid, "media_duration": vid_dur})
    return JSONResponse({"title": cfg.get("title", ""),
                         "hook": cfg.get("hook", "The stories everyone in AI is talking about."),
                         "ratio": (cfg.get("ratio") or "square"),
                         "slides": slides, "categories": SLIDE_CATEGORIES})


@app.post("/api/update-slide-text")
async def api_update_slide_text(request: Request) -> JSONResponse:
    """Write edited cover title + slide title/body/category back into
    group_config.yaml (media/order untouched). Re-render to apply."""
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    try:
        import yaml
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if "title" in body:
            cfg["title"] = str(body["title"]).strip()
        if "hook" in body:
            cfg["hook"] = str(body["hook"]).strip()
        edits = body.get("slides") or []
        slides = cfg.get("slides") or []
        for i, e in enumerate(edits):
            if i >= len(slides):
                break
            if "title" in e:
                slides[i]["title"] = str(e["title"]).strip()
            if "body" in e:
                slides[i]["body"] = str(e["body"]).strip()
            if "category" in e and e["category"]:
                slides[i]["category"] = str(e["category"]).strip()
        cfg["slides"] = slides
        cfg_path.write_text(yaml.dump(cfg, default_flow_style=False, allow_unicode=True,
                                      sort_keys=False), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"update failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "note": "text updated; re-render to apply"})


@app.post("/api/reorder-slides")
async def api_reorder_slides(request: Request) -> JSONResponse:
    """Reorder the content slides of a grouped carousel. Body: {dir, order:[...]}
    where `order` is a permutation of the current slide indices (0-based, in the
    `slides:` list order). Writes the reordered list back to group_config.yaml."""
    import yaml
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    order = body.get("order")
    try:
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = cfg.get("slides") or []
        if (not isinstance(order, list)
                or sorted(order) != list(range(len(slides)))):
            return JSONResponse(
                {"error": "order must be a permutation of the slide indices"},
                status_code=400)
        cfg["slides"] = [slides[i] for i in order]
        cfg_path.write_text(yaml.dump(cfg, default_flow_style=False,
                                      allow_unicode=True, sort_keys=False),
                            encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"reorder failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "note": "slides reordered; re-render to apply"})


@app.post("/api/delete-slide")
async def api_delete_slide(request: Request) -> JSONResponse:
    """Drop one content slide from a grouped carousel. Body: {dir, index}
    where `index` is the 0-based position in the `slides:` list. Writes the
    shortened list back to group_config.yaml; the next render regenerates the
    slide_N files (its stale-slide cleanup removes the now-out-of-range one).
    Refuses to delete the last remaining slide."""
    import yaml
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    index = body.get("index")
    try:
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        slides = cfg.get("slides") or []
        if not isinstance(index, int) or not (0 <= index < len(slides)):
            return JSONResponse({"error": "index out of range"}, status_code=400)
        if len(slides) <= 1:
            return JSONResponse(
                {"error": "can't delete the last slide"}, status_code=400)
        removed = slides.pop(index)
        cfg["slides"] = slides
        cfg_path.write_text(yaml.dump(cfg, default_flow_style=False,
                                      allow_unicode=True, sort_keys=False),
                            encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"delete failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "removed": (removed or {}).get("title", ""),
                         "remaining": len(slides),
                         "note": "slide removed; re-render to apply"})


@app.get("/api/raw-config")
def api_get_raw_config(dir: str) -> JSONResponse:
    """Return the raw group_config.yaml text for direct editing in the UI."""
    d = _safe_post_dir(dir)
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    return JSONResponse({"yaml": cfg_path.read_text(encoding="utf-8")})


@app.post("/api/raw-config")
async def api_save_raw_config(request: Request) -> JSONResponse:
    """Overwrite group_config.yaml with pasted YAML. VALIDATES first: the text
    must parse as a YAML mapping with a non-empty `slides` list, else it's
    rejected (so a bad paste can't corrupt the file). Re-render to apply."""
    import yaml
    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d or not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    cfg_path = d / "group_config.yaml"
    if not cfg_path.exists():
        return JSONResponse({"error": "not a grouped carousel"}, status_code=400)
    text = body.get("yaml", "")
    try:
        parsed = yaml.safe_load(text)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"invalid YAML: {e}"}, status_code=400)
    if not isinstance(parsed, dict):
        return JSONResponse({"error": "YAML must be a mapping (key: value …)"}, status_code=400)
    if not isinstance(parsed.get("slides"), list) or not parsed["slides"]:
        return JSONResponse({"error": "config must have a non-empty 'slides:' list"}, status_code=400)
    # write a timestamped backup alongside, then save (atomic via temp + replace)
    try:
        bak = cfg_path.with_suffix(".yaml.bak")
        if not bak.exists():
            bak.write_text(cfg_path.read_text(encoding="utf-8"), encoding="utf-8")
        tmp = cfg_path.with_suffix(".yaml.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(str(tmp), str(cfg_path))
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"save failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "note": "config saved; re-render to apply"})


@app.post("/api/delete-post")
async def api_delete_post(request: Request) -> JSONResponse:
    """Delete a produced post directory. On macOS, move it into ~/.Trash so it's
    recoverable (with a numeric suffix on name collision); elsewhere rmtree."""
    import shutil

    body = await request.json()
    d = _safe_post_dir(body.get("dir", ""))
    if not d:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not d.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    try:
        trash = Path.home() / ".Trash"
        if sys.platform == "darwin" and trash.is_dir():
            dest = trash / d.name
            n = 1
            while dest.exists():
                dest = trash / f"{d.name} ({n})"
                n += 1
            shutil.move(str(d), str(dest))
            return JSONResponse({"ok": True, "deleted": str(d), "trashed_to": str(dest)})
        shutil.rmtree(d)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"delete failed: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "deleted": str(d)})


def _resolve_argv(cmd: dict, params: dict) -> list[str]:
    argv: list[str] = []
    split_last = cmd.get("argv_split_last")
    for i, tok in enumerate(cmd["argv"]):
        if "{" in tok and "}" in tok:
            # fill placeholder
            filled = tok
            for k, v in params.items():
                filled = filled.replace("{" + k + "}", str(v))
            # if this token is exactly a param that should split into many argv
            is_last = (i == len(cmd["argv"]) - 1)
            if split_last and is_last:
                argv += shlex.split(filled)
            else:
                argv.append(filled)
        else:
            argv.append(tok)
    return argv


async def _spawn(argv: list[str], cwd: str, label: str, branch: str,
                 target_dir: str | None = None) -> JSONResponse:
    """Start a subprocess, capture stdout lines AND parse @@STAGE markers.
    target_dir (if given) records the output dir this run writes to, so the
    re-render endpoint can refuse a second concurrent run for the same dir."""
    run_id = f"run-{int(time.time()*1000)}"
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    rec = {"proc": proc, "lines": [], "events": [], "done": False,
           "cmd": " ".join(shlex.quote(a) for a in argv),
           "label": label, "branch": branch, "target_dir": target_dir,
           "started": time.time(), "returncode": None}
    RUNS[run_id] = rec

    async def pump():
        assert proc.stdout
        async for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("@@STAGE "):
                try:
                    rec["events"].append(json.loads(line[len("@@STAGE "):]))
                except Exception:
                    rec["lines"].append(line)
            else:
                rec["lines"].append(line)
        rec["returncode"] = await proc.wait()
        rec["done"] = True
        _persist_run(run_id, rec)   # save to disk so history survives restarts

    asyncio.create_task(pump())
    return JSONResponse({"run_id": run_id, "cmd": rec["cmd"],
                         "label": rec["label"], "branch": rec["branch"]})


RUNS_DIR = FEAT_ROOT / "output" / "runs"


def _persist_run(run_id: str, rec: dict) -> None:
    """Write a compact run-history record (no live proc handle)."""
    try:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        # pull the run's batch id from events if present
        batch = None
        for e in rec["events"]:
            if e.get("batch"):
                batch = e["batch"]
        (RUNS_DIR / f"{run_id}.json").write_text(json.dumps({
            "run_id": run_id, "label": rec["label"], "branch": rec["branch"],
            "cmd": rec["cmd"], "started": rec["started"],
            "returncode": rec["returncode"], "batch": batch,
            "events": rec["events"], "lines": rec["lines"][-200:],
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


@app.post("/api/run")
async def api_run(request: Request) -> JSONResponse:
    body = await request.json()
    cmd = CATALOG_BY_ID.get(body.get("id"))
    if not cmd:
        return JSONResponse({"error": "unknown command id"}, status_code=400)
    argv = _resolve_argv(cmd, body.get("params", {}))
    return await _spawn(argv, cmd["cwd"], cmd["label"], cmd["branch"])


@app.get("/api/history")
def api_history() -> JSONResponse:
    """All past pipeline runs (persisted to disk), newest first, with a per-stage
    summary so the History page can show the funnel without re-streaming."""
    out = []
    # in-memory live runs first
    seen = set()
    for rid, r in RUNS.items():
        seen.add(rid)
        out.append(_history_summary(rid, {
            "run_id": rid, "label": r["label"], "branch": r["branch"],
            "started": r["started"], "returncode": r["returncode"],
            "events": r["events"], "done": r["done"]}))
    # then persisted ones not already live
    if RUNS_DIR.exists():
        for f in sorted(RUNS_DIR.glob("*.json"), reverse=True):
            if f.stem in seen:
                continue
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            obj["done"] = True
            out.append(_history_summary(f.stem, obj))
    out.sort(key=lambda r: r.get("started") or 0, reverse=True)
    return JSONResponse({"runs": out})


def _history_summary(run_id: str, obj: dict) -> dict:
    """Condense a run's events into stage counts for the history list."""
    ev = obj.get("events", [])
    by = {}
    for e in ev:
        if e.get("status") in ("done", "picked"):
            by[e["stage"]] = e
    label_only = obj.get("label", "")
    return {
        "run_id": run_id, "label": label_only, "branch": obj.get("branch"),
        "started": obj.get("started"), "done": obj.get("done"),
        "returncode": obj.get("returncode"), "batch": obj.get("batch"),
        "scraped": (by.get("scrape") or {}).get("scraped"),
        "kept": (by.get("rank") or {}).get("kept"),
        "formats": (by.get("rank") or {}).get("formats") or (by.get("produce") or {}).get("formats"),
        "produced": (by.get("done") or by.get("produce") or {}).get("produced"),
    }


@app.get("/api/runs/{run_id}/stream")
async def api_stream(run_id: str):
    rec = RUNS.get(run_id)
    if not rec:
        return JSONResponse({"error": "unknown run"}, status_code=404)

    async def gen():
        sent_lines = 0
        sent_events = 0
        while True:
            while sent_lines < len(rec["lines"]):
                yield f"data: {json.dumps({'line': rec['lines'][sent_lines]})}\n\n"
                sent_lines += 1
            while sent_events < len(rec["events"]):
                yield f"data: {json.dumps({'event': rec['events'][sent_events]})}\n\n"
                sent_events += 1
            if rec["done"] and sent_lines >= len(rec["lines"]) and sent_events >= len(rec["events"]):
                yield f"data: {json.dumps({'done': True, 'returncode': rec['returncode']})}\n\n"
                return
            await asyncio.sleep(0.4)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/runs")
def api_runs() -> JSONResponse:
    return JSONResponse({"runs": [
        {"run_id": rid, "label": r["label"], "branch": r["branch"],
         "cmd": r["cmd"], "done": r["done"], "returncode": r["returncode"],
         "lines": len(r["lines"]), "started": r["started"]}
        for rid, r in sorted(RUNS.items(), reverse=True)
    ]})


@app.get("/api/runs/{run_id}/state")
def api_run_state(run_id: str) -> JSONResponse:
    """Full snapshot of a run so a returning tab can rebuild without streaming."""
    rec = RUNS.get(run_id)
    if not rec:
        return JSONResponse({"error": "unknown run"}, status_code=404)
    return JSONResponse({
        "run_id": run_id, "label": rec["label"], "branch": rec["branch"],
        "cmd": rec["cmd"], "done": rec["done"], "returncode": rec["returncode"],
        "started": rec["started"], "lines": rec["lines"], "events": rec["events"],
    })


@app.post("/api/open-folder")
async def api_open_folder(request: Request) -> JSONResponse:
    """Reveal a produced post's folder in the OS file manager (Finder on macOS).

    Only opens dirs that resolve INSIDE one of the known worktree roots — the
    same guard the /media route uses — so this can't be coaxed into opening an
    arbitrary path on the host."""
    body = await request.json()
    raw = body.get("dir", "")
    target = Path(raw)
    if not target.is_absolute():
        target = (FEAT_ROOT / raw)
    target = target.resolve()
    # must live under a known worktree root
    inside = any(_is_within(target, root) for root in (FEAT_ROOT, MAIN_ROOT))
    if not inside:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not target.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    if target.is_file():
        target = target.parent
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", str(target)], check=True)
        elif sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", str(target)], check=True)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"could not open: {e}"}, status_code=500)
    return JSONResponse({"ok": True, "opened": str(target)})


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


@app.get("/media/{tag}/{path:path}")
def media(tag: str, path: str):
    root = FEAT_ROOT if tag == "feat" else MAIN_ROOT
    full = (root / path).resolve()
    try:
        full.relative_to(root.resolve())   # path-traversal guard
    except ValueError:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not full.exists():
        return JSONResponse({"error": "not found"}, status_code=404)
    # discourage stale caching so re-rendered assets always reflect the latest bytes
    return FileResponse(str(full), headers={"Cache-Control": "no-cache, max-age=0"})


if __name__ == "__main__":
    import uvicorn
    print(f"\n  Binary Feed Control Room")
    print(f"  feat worktree: {FEAT_ROOT}")
    print(f"  main worktree: {MAIN_ROOT}  ({'present' if MAIN_ROOT.exists() else 'MISSING'})")
    print(f"  layers: {len(CATALOG)}  |  pipeline stages: {len(PIPELINE['stages'])}")
    print(f"\n  Layers page:   http://127.0.0.1:8765/")
    print(f"  Pipeline page: http://127.0.0.1:8765/pipeline\n")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
