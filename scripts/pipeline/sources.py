from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path

from scripts.pipeline import Report  # the callback alias (DECISIONS D1: scripts. prefix)
from scripts.pipeline.relevance import NEUTRAL_SCORE  # mid-scale fallback relevance
from scripts.pipeline.state import bucket_text_length

# fetch_reddit.py lives in scripts/ (the parent package). Imported as a library
# via the scripts. prefix per DECISIONS D1 — the repo root is on sys.path and
# scripts/__init__.py makes `scripts` a real package. NO sys.path.insert shim,
# so engine.py importing the same name gets the SAME module object.
from scripts.fetch_reddit import fetch_post_playwright

from scripts.pipeline import relevance as _relevance  # module alias: tests monkeypatch _relevance.judge_relevance / _relevance_enabled

log = logging.getLogger("pipeline.sources")

REPO_ROOT = Path(__file__).resolve().parents[2]   # .../ai-news-shorts-channel
RAW_DIR = REPO_ROOT / "data" / "raw"

# Black-box heartbeat cadence (spec §5.3, DECISIONS D10): while a blocking
# Playwright scrape runs, emit a bare report() ~every 2s so the stall timer
# stays fresh and a healthy scrape never shows "⚠ stalled?".
HEARTBEAT_INTERVAL_SECONDS = 2.0


# --- pure helpers --------------------------------------------------------

def _parse_count(raw) -> int:
    """Parse a Reddit-style count that may be an int, a plain numeric string,
    or an abbreviated form like '1.2k' / '15K' / '2.3m'. Returns 0 on anything
    unparseable."""
    if isinstance(raw, (int, float)):
        return int(raw)
    s = str(raw or "").strip().lower().replace(",", "")
    if not s:
        return 0
    mult = 1
    if s and s[-1] in ("k", "m", "b"):
        mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[s[-1]]
        s = s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return 0


def dedup_key(c: dict) -> str:
    """Primary collapse key for the merged pool: url, else id, else ''."""
    return c.get("url") or c.get("id") or ""


# Words too generic to help tell two stories apart — dropped before comparing
# titles, so "Scientists build synthetic cell…" and "This cell is manmade…" still
# collide on their meaningful tokens (synthetic, cell, built, scratch…).
_TITLE_STOPWORDS = frozenset("""
a an the this that these those and or but for nor so yet of to in on at by with
from into over after new first time says say said is are was were be been being
it its it's has have had will would can could may might just now new update report
i you he she they we my your our their how what why when who which than then as
about like get got make made new latest breaking exclusive video watch look
ai artificial intelligence tech technology model models openai
""".split())

def _title_tokens(title: str) -> frozenset[str]:
    """Significant lowercased word tokens of a title, minus stopwords and short
    noise, for near-duplicate detection across different sources/URLs."""
    words = re.findall(r"[a-z0-9]+", str(title or "").lower())
    return frozenset(w for w in words if len(w) > 2 and w not in _TITLE_STOPWORDS)


def _same_story(cand: frozenset[str], cluster: frozenset[str]) -> bool:
    """True if `cand`'s title tokens describe the same story as a kept cluster.

    Cross-source headlines for one story often share only a few distinctive
    content words ("cell", "grows", "divides"), so we key off the COUNT of shared
    meaningful tokens rather than a high Jaccard ratio:
      - 3+ shared distinctive words  → same story (rare for unrelated posts), or
      - exactly 2 shared, but they dominate the shorter title (containment ≥ 0.66)
        or the titles are broadly similar (Jaccard ≥ 0.5).
    `cluster` is the running UNION of all titles already merged into the keeper,
    so a divergently-worded version still matches via the cluster's vocabulary."""
    if not cand or not cluster:
        return False
    inter = len(cand & cluster)
    if inter >= 3:
        return True
    if inter < 2:
        return False
    containment = inter / min(len(cand), len(cluster))
    jaccard = inter / len(cand | cluster)
    return containment >= 0.66 or jaccard >= 0.5


def _collapse_similar_titles(pool: list[dict]) -> list[dict]:
    """Second dedup pass: collapse posts that tell the SAME story under different
    URLs (e.g. Quanta + NYT + a Reddit crosspost of one discovery). Assumes `pool`
    is already sorted best-first, so the first occurrence (highest engagement) is
    the keeper. Each keeper carries a growing UNION of its cluster's title tokens
    so later, differently-worded versions still collapse. O(n·k) where k = number
    of distinct stories kept."""
    kept: list[dict] = []
    clusters: list[set[str]] = []   # running token union per kept story
    for c in pool:
        toks = _title_tokens(c.get("title"))
        hit = None
        if toks:
            for cl in clusters:
                if _same_story(toks, frozenset(cl)):
                    hit = cl
                    break
        if hit is not None:
            hit |= toks   # fold this duplicate's vocabulary into the cluster
            continue      # a higher-engagement version is already kept
        kept.append(c)
        clusters.append(set(toks))
    return kept


def engagement_key(c: dict) -> tuple[int, int]:
    """DESCENDING sort key. Primary: score; tiebreak: num_comments.

    Routes through _parse_count so abbreviated strings ('1.2k', '15K', '2.3m'),
    None, missing keys, and plain ints all coerce safely to int. This is the
    safety net that keeps the sort from comparing str vs int or raising on
    abbreviated Reddit counts.
    """
    return (_parse_count(c.get("score")), _parse_count(c.get("num_comments")))


def fallback_id(url: str) -> str:
    """Stable id when a source lacks one."""
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


# --- RSS source (read newest data/raw/<date>.jsonl, read-only) ----------

def _normalize_rss_row(row: dict) -> dict:
    """Normalize one data/raw/*.jsonl row into the candidate dict (CONTRACTS §2)."""
    title = row.get("title") or ""
    body = row.get("body") or ""
    return {
        "id": row.get("id") or "",
        "source": "rss",
        "source_handle": row.get("source_handle") or "",
        "url": row.get("url") or "",
        "title": title,
        "body": body,
        "author": row.get("author") or "",
        "posted_at": row.get("posted_at") or "",
        "score": int(row.get("score") or 0),
        "num_comments": 0,
        "media_type": "none",
        "media_url": None,
        "has_screenshot": False,
        "text_length": bucket_text_length(title + body),
        "tags": list(row.get("tags") or []),
        "raw": row,
    }


def _newest_jsonl(raw_dir: Path) -> Path | None:
    """Return the lexicographically-last <date>.jsonl in raw_dir, or None.

    Filenames are YYYY-MM-DD.jsonl so lexical sort == chronological sort.
    """
    if not raw_dir.is_dir():
        return None
    files = sorted(raw_dir.glob("*.jsonl"))
    return files[-1] if files else None


def read_links(urls: list[str], report: Report) -> list[dict]:
    """Scrape arbitrary web page URLs as source candidates (discovery-time).

    Unlike `read_url` (which Playwright-fetches as if it's a Reddit post), this
    is purpose-built for article/blog pages: it extracts the og:title (or <title>),
    og:description, og:image, and first ~2000 chars of article text — enough for
    the LLM relevance judge and then enrich to draft from.

    Each scraped page becomes one candidate in the pool, scoring 0 engagement (so
    they rank by relevance, not social signals). Use `--links` on the CLI or the
    dashboard's "Scrape these links too" field.
    """
    if not urls:
        return []
    report("discover", f"scraping {len(urls)} link(s)…", None)
    out: list[dict] = []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ))
            for url in urls:
                url = url.strip()
                if not url:
                    continue
                report("discover", f"scraping {url[:60]}…", None)
                try:
                    page = ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    page.wait_for_timeout(2000)

                    def meta(prop: str) -> str:
                        el = page.locator(
                            f'meta[property="{prop}"], meta[name="{prop}"]').first
                        try:
                            if el.count() > 0:
                                return (el.get_attribute("content", timeout=2000) or "").strip()
                        except Exception:
                            pass
                        return ""

                    title = meta("og:title") or page.title() or ""
                    desc = meta("og:description") or meta("description") or ""
                    og_image = meta("og:image") or None

                    text = ""
                    for sel in ("article", "main", "[role='main']",
                                ".post-content", ".entry-content"):
                        el = page.locator(sel).first
                        if el.count() > 0:
                            try:
                                text = el.inner_text(timeout=3000)
                                break
                            except Exception:
                                continue
                    if not text:
                        try:
                            text = page.locator("body").inner_text(timeout=3000)
                        except Exception:
                            text = ""
                    page.close()

                    out.append({
                        "id": fallback_id(url),
                        "source": "link",
                        "source_handle": url.split("/")[2] if "/" in url else "link",
                        "url": url,
                        "title": title[:200],
                        "body": (desc or text[:500]).strip(),
                        "author": "",
                        "posted_at": "",
                        "score": 0,
                        "num_comments": 0,
                        "media_type": "image" if og_image else "none",
                        "media_url": og_image,
                        "has_screenshot": False,
                        "text_length": bucket_text_length(title + text[:2000]),
                        "tags": [],
                        "raw": {"text": text[:2000], "og_image": og_image,
                                "og_description": desc},
                    })
                    log.info("link scraped: %s → %r", url[:60], title[:60])
                except Exception as e:  # noqa: BLE001 — one link failing never kills the batch
                    log.warning("link scrape failed for %s: %s", url[:60], e)
            browser.close()
    except Exception as e:  # noqa: BLE001
        log.warning("link scrape session failed: %s", e)
    report("discover", f"scraped {len(out)} link candidates", None)
    return out


def read_rss(report: Report) -> list[dict]:
    """Read the NEWEST existing data/raw/<YYYY-MM-DD>.jsonl (one JSON object per
    line) and normalize each row to a candidate. Does NOT run ingest.py. Returns
    [] if no jsonl files exist."""
    newest = _newest_jsonl(RAW_DIR)
    if newest is None:
        report("discover", "no RSS data/raw/*.jsonl found", None)
        return []
    report("discover", f"reading {newest.name}…", None)
    out: list[dict] = []
    for line in newest.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            log.warning("skipping malformed jsonl line in %s", newest.name)
            continue
        if isinstance(row, dict):
            out.append(_normalize_rss_row(row))
    report("discover", f"read {len(out)} from {newest.name}", None)
    return out


# --- reddit + url normalizers --------------------------------------------

def _reddit_media_type(attrs: dict) -> str:
    """Map reddit shreddit / fetch attrs to media_type ("video"|"image"|"none")."""
    if attrs.get("is_video"):
        return "video"
    if attrs.get("media_url") or attrs.get("gallery_urls"):
        return "image"
    return "none"


def _normalize_reddit_post(attrs: dict) -> dict:
    """Normalize SCRAPE-path reddit attrs into a candidate (issue major #3).

    `attrs` is the dict read_reddit hand-builds from the shreddit-post regex:
    post-title, subreddit, author, score (STRING), num_comments (STRING),
    is_video, media_url, gallery_urls, permalink. Do NOT pass a
    fetch_post_playwright dict here — that goes through _normalize_url_fetch.
    """
    title = attrs.get("post-title") or ""
    body = attrs.get("selftext") or ""
    subreddit = attrs.get("subreddit") or ""
    permalink = attrs.get("permalink") or ""
    media_type = _reddit_media_type(attrs)
    has_screenshot = bool(attrs.get("_screenshot_bytes"))
    return {
        "id": attrs.get("id") or fallback_id(permalink or title),
        "source": "reddit",
        "source_handle": f"r/{subreddit}" if subreddit else "reddit",
        "url": f"https://www.reddit.com{permalink}" if permalink else "",
        "title": title,
        "body": body,
        "author": attrs.get("author") or "",
        "posted_at": attrs.get("posted_at") or "",
        "score": _parse_count(attrs.get("score")),       # may be "1.2k" on scrape path
        "num_comments": _parse_count(attrs.get("num_comments")),
        "media_type": media_type,
        "media_url": attrs.get("media_url") or None,
        "has_screenshot": has_screenshot,
        "text_length": bucket_text_length(title + body),
        "tags": list(attrs.get("tags") or []),
        "raw": attrs,
    }


def _normalize_url_fetch(fetch: dict, url: str) -> dict:
    """Normalize FETCH-dict path: a single fetch_post_playwright(url) dict into a
    candidate (issue major #3). Reads `title`/`selftext` and ALREADY-INT
    score/num_comments. Pops `_screenshot_bytes` (raw bytes, not JSON
    serializable) before storing the raw passthrough; records its presence in
    `has_screenshot`.
    """
    raw = dict(fetch)
    screenshot_bytes = raw.pop("_screenshot_bytes", None)
    title = raw.get("title") or ""
    body = raw.get("selftext") or ""
    media_type = _reddit_media_type(raw)
    return {
        "id": fallback_id(url),
        "source": "url",
        "source_handle": "url",
        "url": url,
        "title": title,
        "body": body,
        "author": raw.get("author") or "",
        "posted_at": raw.get("posted_at") or "",
        "score": int(raw.get("score") or 0),
        "num_comments": int(raw.get("num_comments") or 0),
        "media_type": media_type,
        "media_url": raw.get("media_url") or None,   # "" -> None for text posts
        "has_screenshot": bool(screenshot_bytes),
        "text_length": bucket_text_length(title + body),
        "tags": [],
        "raw": raw,
    }


def read_url(url: str, report: Report) -> list[dict]:
    """Single fetch_reddit.fetch_post_playwright(url) -> [candidate] (length 0 or 1).
    Pops `_screenshot_bytes` from the fetch dict before normalizing."""
    report("discover", f"fetching {url}…", None)
    fetch = fetch_post_playwright(url)
    if not fetch:
        report("discover", f"no post found at {url}", None)
        return []
    return [_normalize_url_fetch(fetch, url)]


# --- reddit source (Playwright scrape with black-box heartbeat) ----------

def _heartbeat(report: Report, stop_event: threading.Event, label: str) -> None:
    """Emit a bare report("discover", label, None) ~every 2s until stop_event is
    set. Runs on a daemon thread alongside the blocking Playwright work so the
    stall timer stays fresh (spec §5.3). Uses Event.wait(timeout) as the sleep
    so stopping is immediate and testable with a fake event."""
    while not stop_event.wait(HEARTBEAT_INTERVAL_SECONDS):
        report("discover", label, None)


def _scrape_subreddit(name: str, report: Report) -> list[dict]:
    """Load one subreddit's /hot/ page (blocking) under a 2s heartbeat, parse
    shreddit-post tags, and return candidates. Returns [] on network/timeout."""
    # Playwright is imported locally (deferred) so the module can be imported
    # without a browser installed (e.g. in tests that monkeypatch read_reddit).
    from playwright.sync_api import sync_playwright

    handle = f"r/{name}"
    label = f"scanning {handle}…"
    report("discover", label, None)

    stop = threading.Event()
    hb = threading.Thread(
        target=_heartbeat, args=(report, stop, label), daemon=True
    )
    hb.start()
    html = ""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ))
            page = ctx.new_page()
            try:
                page.goto(
                    f"https://www.reddit.com/r/{name}/hot/",
                    wait_until="domcontentloaded",
                    timeout=20000,
                )
                page.wait_for_timeout(5000)
                html = page.content()
            except Exception as e:  # network/timeout — skip this sub, keep going
                log.warning("failed to load %s: %s", handle, e)
                html = ""
            browser.close()
    finally:
        stop.set()           # stop the heartbeat no matter what
        hb.join(timeout=5)

    out: list[dict] = []
    for tag in re.findall(r"<shreddit-post[^>]+>", html):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*?)"', tag))
        title = attrs.get("post-title", "")
        if not title:
            continue
        content_href = attrs.get("content-href", "")
        post_type = attrs.get("post-type", "")
        is_video = "is-video-post" in tag or post_type == "video"
        is_gallery = post_type == "gallery"
        media_url = None
        if not is_video and not is_gallery:
            if any(h in content_href for h in ("i.redd.it", "i.imgur.com", "preview.redd.it")):
                media_url = content_href
            elif post_type == "image":
                media_url = content_href or None
        out.append(
            _normalize_reddit_post(
                {
                    "post-title": title,
                    "subreddit": attrs.get("subreddit", name),
                    "author": attrs.get("author", ""),
                    "score": attrs.get("score", "0"),
                    "num_comments": attrs.get("comment-count", "0"),
                    "is_video": is_video,
                    "media_url": media_url,
                    "gallery_urls": [] if not is_gallery else [content_href],
                    "permalink": attrs.get("permalink", ""),
                }
            )
        )
    report("discover", f"{handle}: {len(out)} so far", None)
    return out


def read_reddit(subreddits: list[str], report: Report, limit: int | None = None) -> list[dict]:
    """Playwright scrape of each subreddit -> list[candidate]. Black-box stage:
    one report() per sub plus a ~2s heartbeat during the blocking page load
    (spec §5.3); pct stays None. (mirrors current autopilot.discover_posts
    shreddit-post extraction).

    limit: if given, cap the number of posts kept per subreddit (applied after
    scraping, before extending the pool).
    """
    out: list[dict] = []
    for sub in subreddits:
        name = sub[2:] if sub.startswith("r/") else sub
        posts = _scrape_subreddit(name, report)
        if limit is not None and limit > 0:
            posts = posts[:limit]
        out.extend(posts)
        time.sleep(1)
    return out


# --- merge / dedup / sort + top-level discover ---------------------------

def _merge_dedup_sort(candidates: list[dict]) -> list[dict]:
    """Collapse by dedup_key (keep higher engagement on collision), then sort
    DESCENDING by engagement_key. Empty-string keys are never merged together.
    """
    best: dict[str, dict] = {}
    no_key: list[dict] = []
    for c in candidates:
        k = dedup_key(c)
        if not k:
            no_key.append(c)
            continue
        existing = best.get(k)
        if existing is None or engagement_key(c) > engagement_key(existing):
            best[k] = c
    pool = list(best.values()) + no_key
    pool.sort(key=engagement_key, reverse=True)
    # Second pass: collapse the SAME story appearing under different URLs (e.g. a
    # discovery covered by Quanta + NYT + a Reddit crosspost). Runs after the sort
    # so the highest-engagement version of each story is the one kept.
    pool = _collapse_similar_titles(pool)
    return pool


# Blend weights: relevance is dominant (0..100), engagement is a lift (0..30).
RELEVANCE_WEIGHT = 10.0
ENGAGEMENT_WEIGHT = 3.0

# Max candidates sent to the LLM relevance judge in one pass. The pool is sorted
# by engagement first, so this keeps the most-discussed posts; the RSS/X archive
# can otherwise hand thousands of rows to a single judge call.
RELEVANCE_JUDGE_CAP = 80


def _apply_relevance(candidates: list[dict], verdicts: dict[str, dict]) -> list[dict]:
    """Drop !keep candidates, annotate survivors with relevance/reason/final_score,
    and sort DESC by final_score (tiebroken by num_comments).

    verdicts is keyed by synthetic key 'c{i}' aligned to candidates[i] — the SAME
    enumeration judge_relevance used, so a candidate's own (often empty) id is never
    relied on. Engagement is normalized on a zero-floored basis so negative Reddit
    scores can't sign-flip the ranking."""
    survivors: list[dict] = []
    for i, c in enumerate(candidates):
        v = verdicts.get(f"c{i}", {"relevance": NEUTRAL_SCORE, "keep": True, "reason": ""})
        if not v.get("keep", True):
            continue
        c["relevance"] = float(v.get("relevance", NEUTRAL_SCORE))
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


def discover(sources: dict, report: Report) -> list[dict]:
    """Pull candidates from all enabled sources into one ranked pool.

    sources schema (from Screen 1):
        {
          "reddit_subs": list[str],   # e.g. ["r/LocalLLaMA"]; [] = skip
          "rss_feeds":   bool,        # True = read latest data/raw/*.jsonl
          "pasted_url":  str | None,  # single URL to fetch, or None
          "link_urls":   list[str],   # arbitrary page URLs to scrape as candidates
          "theme":       str | None,  # one-off roundup topic; dominates ranking
        }

    When `theme` is set, candidates are ranked by fit to that topic (the
    work-backward-from-an-idea flow) and the judge runs even if channel.yaml
    has relevance_filter: false — a themed roundup is inherently a filter.
    """
    pool: list[dict] = []
    reddit_subs = sources.get("reddit_subs") or []
    if reddit_subs:
        limit = sources.get("limit") or None
        pool.extend(read_reddit(reddit_subs, report, limit=limit))
    if sources.get("rss_feeds"):
        pool.extend(read_rss(report))
    pasted_url = sources.get("pasted_url")
    if pasted_url:
        pool.extend(read_url(pasted_url, report))
    for url in (sources.get("pasted_urls") or []):
        pool.extend(read_url(url, report))
    link_urls = sources.get("link_urls") or []
    if link_urls:
        pool.extend(read_links(link_urls, report))
    pool = _merge_dedup_sort(pool)

    # Cap the pool BEFORE the LLM relevance judge. The RSS archive (data/raw/*.jsonl)
    # can hold thousands of historical rows; scoring all of them in one call is slow,
    # expensive, and previously overflowed the CLI argv limit. _merge_dedup_sort has
    # already sorted by engagement, so we keep the top RELEVANCE_JUDGE_CAP and let the
    # judge rank within that. (Reddit-only pools are tiny and unaffected.)
    if len(pool) > RELEVANCE_JUDGE_CAP:
        report("discover", f"capping {len(pool)} → {RELEVANCE_JUDGE_CAP} by engagement", None)
        pool = pool[:RELEVANCE_JUDGE_CAP]

    # Niche-relevance pass (gated by channel.yaml relevance_filter). Runs under
    # the existing heartbeat so the 15-30s judge call doesn't trip the stall timer.
    # A theme forces the judge on regardless of the channel.yaml switch.
    theme = (sources.get("theme") or "").strip() or None
    if pool and (theme or _relevance.relevance_enabled()):
        stop = threading.Event()
        hb_msg = f"judging theme “{theme}”…" if theme else "judging relevance…"
        hb = threading.Thread(
            target=_heartbeat, args=(report, stop, hb_msg), daemon=True
        )
        hb.start()
        try:
            verdicts = _relevance.judge_relevance(pool, report, theme=theme)
        finally:
            stop.set()
            hb.join(timeout=5)
        before = len(pool)
        pool = _apply_relevance(pool, verdicts)
        log.info("relevance%s: kept %d / %d",
                 f" (theme={theme!r})" if theme else "", len(pool), before)

    report("discover", f"found {len(pool)} candidates", 1.0)
    return pool
