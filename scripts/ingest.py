#!/usr/bin/env python3
"""
ingest.py — Layer 1 (Ingestion) pull script for ai-news-shorts.

Reads sources.yaml, polls each source (RSSHub or native RSS), normalizes items
into the canonical schema, dedups by sha256(url), and appends to a daily JSONL
archive at data/raw/<YYYY-MM-DD>.jsonl.

Usage:
    ./ingest.sh                      # full run, all tiers
    ./ingest.sh --tier=hot           # just the hot tier
    ./ingest.sh --dry-run            # parse but don't write
    ./ingest.sh --verbose            # log every item

Output:
    data/raw/<date>.jsonl            # one JSON object per line
    data/source_health.json          # per-source last-success timestamps

Design notes:
    - Per-source try/except — one bad feed never breaks the run.
    - URL canonicalization strips utm_*, fbclid, gclid before hashing.
    - Politeness delay (2s) between source fetches.
    - Idempotent on the same date — re-running appends only NEW ids.

Reference: ../ai-news-shorts/layers/01-ingestion.md
"""

import argparse
import datetime as dt
import hashlib
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser  # type: ignore
import yaml  # type: ignore

# ============================================================================
# Constants & paths
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCES_YAML = REPO_ROOT / "sources.yaml"
DATA_RAW_DIR = REPO_ROOT / "data" / "raw"
SOURCE_HEALTH_FILE = REPO_ROOT / "data" / "source_health.json"

# Strip these tracking params before hashing the URL
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "ref_url",
    "_hsenc", "_hsmi", "hsCtaTracking",
}

POLITENESS_DELAY_SEC = 2.0
USER_AGENT = "ai-news-shorts-ingest/0.1 (+personal-project; mnuqwe@)"


# ============================================================================
# Logging
# ============================================================================

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("ingest")


# ============================================================================
# Helpers
# ============================================================================

def canonicalize_url(url: str) -> str:
    """Strip tracking params; normalize to remove fragments."""
    if not url:
        return url
    parts = urlsplit(url)
    query_pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if k.lower() not in TRACKING_PARAMS]
    canonical = urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path,
        urlencode(query_pairs),
        "",  # drop fragment
    ))
    return canonical


def make_id(url: str, fallback_seed: str) -> str:
    """Stable ID. sha256(canonical url) or sha256(fallback) if no URL."""
    seed = canonicalize_url(url) if url else fallback_seed
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def parse_posted_at(entry: Any) -> str | None:
    """Best-effort extract a published timestamp; return ISO-8601 UTC."""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)
        if t:
            try:
                return dt.datetime(*t[:6], tzinfo=dt.timezone.utc).isoformat()
            except Exception:
                pass
    return None


def normalize_entry(source: dict, entry: Any) -> dict | None:
    """Map a feedparser entry → our canonical schema. Return None on garbage."""
    raw_url = (entry.get("link") if isinstance(entry, dict) else getattr(entry, "link", "")) or ""
    title = (entry.get("title") if isinstance(entry, dict) else getattr(entry, "title", "")) or ""
    title = title.strip()
    if not title and not raw_url:
        return None  # skip empty entries
    canonical_url = canonicalize_url(raw_url)
    fallback_seed = f"{source['source']}|{source['handle']}|{title}"
    item_id = make_id(canonical_url, fallback_seed)

    body = ""
    summary = entry.get("summary") if isinstance(entry, dict) else getattr(entry, "summary", "")
    if summary:
        body = summary
    elif "content" in entry and entry["content"]:
        body = entry["content"][0].get("value", "")

    author = ""
    author_field = entry.get("author") if isinstance(entry, dict) else getattr(entry, "author", "")
    if author_field:
        author = str(author_field).strip()

    return {
        "id": item_id,
        "source": source["source"],
        "source_handle": source["handle"],
        "url": canonical_url,
        "title": title[:280],
        "body": body[:5000] if body else None,
        "author": author or None,
        "posted_at": parse_posted_at(entry),
        "ingested_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "raw_payload": None,  # not storing raw to keep JSONL small; flip if needed
        "embeddings": None,
        "score": None,
        "status": "raw",
        "tags": [],
    }


def fetch_feed(url: str, source: dict) -> list[dict]:
    """Pull and parse a feed. Return normalized items, [] on failure."""
    try:
        # feedparser respects User-Agent if we set it via parse() kwargs
        feed = feedparser.parse(url, agent=USER_AGENT)
        if feed.bozo and not feed.entries:
            # bozo without entries usually means parse error or 404
            raise RuntimeError(f"feed parse error: {feed.bozo_exception}")
        items = []
        for entry in feed.entries:
            normalized = normalize_entry(source, entry)
            if normalized:
                items.append(normalized)
        return items
    except Exception as e:
        log.warning("  fetch failed for %s: %s", source["handle"], e)
        return []


def load_existing_ids(date_str: str) -> set[str]:
    """Read today's JSONL (if any) and return the set of already-ingested IDs."""
    path = DATA_RAW_DIR / f"{date_str}.jsonl"
    if not path.exists():
        return set()
    ids = set()
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                ids.add(json.loads(line)["id"])
            except Exception:
                continue  # skip malformed lines
    return ids


def append_jsonl(date_str: str, items: list[dict]) -> None:
    DATA_RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_RAW_DIR / f"{date_str}.jsonl"
    with path.open("a", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def update_source_health(handle: str, ok: bool, count: int = 0) -> None:
    SOURCE_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    health: dict[str, Any] = {}
    if SOURCE_HEALTH_FILE.exists():
        try:
            health = json.loads(SOURCE_HEALTH_FILE.read_text())
        except Exception:
            health = {}
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    entry = health.get(handle, {})
    if ok:
        entry["last_success_ts"] = now_iso
        entry["last_success_count"] = count
    else:
        entry["last_failure_ts"] = now_iso
    entry["last_attempt_ts"] = now_iso
    health[handle] = entry
    SOURCE_HEALTH_FILE.write_text(json.dumps(health, indent=2, sort_keys=True) + "\n")


# ============================================================================
# Main
# ============================================================================

def main():
    ap = argparse.ArgumentParser(description="ai-news-shorts ingestion (Layer 1)")
    ap.add_argument("--tier", choices=["hot", "warm", "cold", "all"], default="all",
                    help="Which tier(s) to poll")
    ap.add_argument("--dry-run", action="store_true",
                    help="Parse feeds but don't write to disk")
    ap.add_argument("--verbose", action="store_true",
                    help="Log every fetched item")
    args = ap.parse_args()

    if args.verbose:
        log.setLevel(logging.DEBUG)

    # Load sources
    if not SOURCES_YAML.exists():
        log.error("sources.yaml not found at %s", SOURCES_YAML)
        sys.exit(1)
    sources_cfg = yaml.safe_load(SOURCES_YAML.read_text())

    tiers_to_run = ["hot", "warm", "cold"] if args.tier == "all" else [args.tier]
    sources: list[dict] = []
    for tier in tiers_to_run:
        for s in sources_cfg.get(tier, []) or []:
            s["_tier"] = tier
            sources.append(s)

    log.info("Loaded %d sources across tiers: %s", len(sources), ", ".join(tiers_to_run))

    # Skip placeholder URLs (e.g. YouTube channels with REPLACE_WITH_UC_ID)
    real_sources = [s for s in sources if "REPLACE_WITH" not in s["url"]]
    skipped = len(sources) - len(real_sources)
    if skipped:
        log.info("Skipping %d sources with placeholder URLs (fill in sources.yaml)", skipped)
    sources = real_sources

    # Determine target date and load existing IDs for dedup
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    existing_ids = load_existing_ids(today) if not args.dry_run else set()
    log.info("Today's JSONL has %d existing items (will dedup)", len(existing_ids))

    # Poll each source
    total_new = 0
    total_dup = 0
    failures = []
    new_items_per_source: dict[str, int] = {}
    for i, source in enumerate(sources, 1):
        log.info("[%d/%d] %s (%s, %s tier)",
                 i, len(sources), source["handle"], source["source"], source["_tier"])
        items = fetch_feed(source["url"], source)
        if not items:
            failures.append(source["handle"])
            update_source_health(source["handle"], ok=False)
            time.sleep(POLITENESS_DELAY_SEC)
            continue

        # dedup against today's archive
        new_items = [item for item in items if item["id"] not in existing_ids]
        total_dup += len(items) - len(new_items)
        total_new += len(new_items)
        new_items_per_source[source["handle"]] = len(new_items)

        for item in new_items:
            existing_ids.add(item["id"])
            if args.verbose:
                log.debug("  + %s — %s", item["title"][:60], item["url"])

        if not args.dry_run and new_items:
            append_jsonl(today, new_items)

        update_source_health(source["handle"], ok=True, count=len(new_items))
        time.sleep(POLITENESS_DELAY_SEC)

    # Summary
    log.info("=" * 60)
    log.info("Run complete (date: %s, tier: %s, dry-run: %s)",
             today, args.tier, args.dry_run)
    log.info("Sources OK: %d | Sources failed: %d", len(sources) - len(failures), len(failures))
    log.info("New items: %d | Already-seen items: %d", total_new, total_dup)
    if failures:
        log.warning("Failed sources: %s", ", ".join(failures))
    if args.dry_run:
        log.info("(dry-run — nothing written to disk)")
    else:
        log.info("Output: %s", DATA_RAW_DIR / f"{today}.jsonl")


if __name__ == "__main__":
    main()
