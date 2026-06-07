#!/usr/bin/env python3
"""
prefilter.py — Layer 2 (Filter & Rank, deterministic prep) for ai-news-shorts.

Reads data/raw/<DATE>.jsonl (Layer 1 output), applies hard filters
(freshness, source-tier allowlist, AI/ML keyword gate, crypto exclusion,
posted-history dedup, title-Jaccard dedup), computes a deterministic
prefilter_score, caps at top-N, and writes data/filtered/<DATE>.json.

The slash command `/rank-today` (Claude Code subscription) consumes
the filtered JSON and produces data/ranked/<DATE>.json. This script
does NOT call any LLM — it's deterministic prep only.

Usage:
    ./prefilter.py                              # today UTC, top-30
    ./prefilter.py --date=2026-06-06            # specific date
    ./prefilter.py --top-n=15                   # smaller cap (saves LLM tokens)
    ./prefilter.py --dry-run                    # parse but don't write
    ./prefilter.py --verbose                    # log every kept/dropped item

Output:
    data/filtered/<date>.json                   # ≤ top-N filtered-items
    data/layer2/rejected/<date>.jsonl           # audit log of dropped items
    data/layer2/run_health.json                 # per-stage counters

Design notes:
    - Per-item try/except — one bad row never breaks the run.
    - Idempotent on the same date — outputs are overwritten cleanly.
    - posted.jsonl missing → bootstrap empty, dedup is no-op.
    - keywords.yml missing → hard fail (essential config).
    - now_utc captured once at run start so freshness is deterministic.

Reference:
    .workflow-scratch/layer-2-build/02-design.md  (locked schemas + algorithm)
    docs/layers/02-filter-rank.md                 (upstream spec)
    docs/operations/claude-code-as-llm.md         (LLM-via-slash-command rationale)
"""

import argparse
import datetime as dt
import hashlib
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import yaml  # type: ignore

# ============================================================================
# Constants & paths
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
KEYWORDS_YAML = REPO_ROOT / "keywords.yml"
DATA_RAW_DIR = REPO_ROOT / "data" / "raw"
DATA_FILTERED_DIR = REPO_ROOT / "data" / "filtered"
DATA_POSTED_FILE = REPO_ROOT / "data" / "posted" / "posted.jsonl"
DATA_REJECTED_DIR = REPO_ROOT / "data" / "layer2" / "rejected"
RUN_HEALTH_FILE = REPO_ROOT / "data" / "layer2" / "run_health.json"

# Freshness windows (hours). Lab announcements get a longer window so
# weekend posts surface on Monday operator runs.
FRESHNESS_HOURS_DEFAULT = 48
FRESHNESS_HOURS_TIER1 = 72

# Title-Jaccard near-duplicate threshold (vs last-N-day posted titles).
# Conservative on purpose; MiniLM upgrade is the v2 path for reword-heavy dups.
JACCARD_THRESHOLD = 0.85
JACCARD_TITLE_MIN_TOKENS = 4  # don't dedup tiny titles — small-set Jaccard is unstable

# Posted-history lookback windows.
POSTED_DEDUP_URL_DAYS = 30
POSTED_DEDUP_TITLE_DAYS = 7

# Output cap default.
DEFAULT_TOP_N = 30

# Body truncation in the filtered output (full body stays in data/raw/).
BODY_TRUNCATE_CHARS = 1500

# Tracking params to strip when canonicalizing URLs for hashing.
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "ref_url",
    "_hsenc", "_hsmi", "hsCtaTracking",
}

# Tiny English stop-word list for title tokenization. Stdlib-only by design.
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "have", "in", "is", "it", "its", "of", "on", "or", "that",
    "the", "this", "to", "was", "were", "will", "with", "you", "your",
    "we", "our", "i", "my", "but", "not", "no", "yes", "if", "so",
    "than", "then", "into", "via", "vs",
}

# Visual-signal regexes (precompiled).
RE_DIGITS_PERCENT = re.compile(r"\d+\s?%")
RE_MODEL_SIZE = re.compile(r"\b\d+(?:\.\d+)?\s?[bBmM]\b")
RE_BENCHMARK = re.compile(r"\b(mmlu|gsm8k|humaneval|mt-bench|arc-agi)\b", re.IGNORECASE)
RE_MEDIA_URL = re.compile(r"https?://\S+\.(?:png|jpe?g|gif|mp4|webp)", re.IGNORECASE)

# HTML cleanup.
RE_BR_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
RE_HTML_TAG = re.compile(r"<[^>]+>")
RE_WHITESPACE = re.compile(r"\s+")

# Token regex for title Jaccard.
RE_TOKEN = re.compile(r"[a-z0-9]+")


# ============================================================================
# Logging
# ============================================================================

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("prefilter")


# ============================================================================
# Helpers
# ============================================================================

def canonicalize_url(url: str) -> str:
    """Strip tracking params + fragment so url_hash is stable across shares."""
    if not url:
        return url
    parts = urlsplit(url)
    query_pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if k.lower() not in TRACKING_PARAMS]
    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path,
        urlencode(query_pairs),
        "",
    ))


def url_hash(url: str) -> str:
    """sha256[:32] of the canonical URL. Matches ingest.py's id scheme."""
    if not url:
        return ""
    return hashlib.sha256(canonicalize_url(url).encode("utf-8")).hexdigest()[:32]


def parse_iso(ts: str | None) -> dt.datetime | None:
    """Parse ISO-8601; return None if unparseable. Always returns tz-aware UTC."""
    if not ts:
        return None
    try:
        # fromisoformat handles "+00:00" suffix in Python 3.11+
        parsed = dt.datetime.fromisoformat(ts)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        return None


def clean_html(text: str | None) -> str:
    """Strip <br/> + other HTML tags, collapse whitespace. Used pre-embed/output."""
    if not text:
        return ""
    text = RE_BR_TAG.sub(" ", text)
    text = RE_HTML_TAG.sub("", text)
    text = RE_WHITESPACE.sub(" ", text)
    return text.strip()


def normalize_handle(handle: str | None) -> str:
    """Lowercase, strip leading @, for tier-map lookup."""
    if not handle:
        return ""
    return handle.lstrip("@").strip().lower()


def tokenize_title(title: str) -> set[str]:
    """Lowercase + alnum-only tokens, minus stop-words. Used for Jaccard."""
    if not title:
        return set()
    tokens = RE_TOKEN.findall(title.lower())
    return {t for t in tokens if t not in STOP_WORDS and len(t) > 1}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = a & b
    union = a | b
    return len(inter) / len(union) if union else 0.0


def has_visual_signal(title: str, body: str) -> bool:
    """Heuristic: digits-with-units, benchmark name, model size, media link."""
    blob = f"{title}\n{body or ''}"
    return bool(
        RE_DIGITS_PERCENT.search(blob)
        or RE_MODEL_SIZE.search(blob)
        or RE_BENCHMARK.search(blob)
        or RE_MEDIA_URL.search(blob)
    )


# ============================================================================
# Loading inputs
# ============================================================================

def load_keywords() -> dict[str, Any]:
    """Hard-fail if keywords.yml missing; silent default would mass-drop everything."""
    if not KEYWORDS_YAML.exists():
        log.error("keywords.yml not found at %s; aborting", KEYWORDS_YAML)
        sys.exit(1)
    cfg = yaml.safe_load(KEYWORDS_YAML.read_text()) or {}
    required = cfg.get("ai_ml_required_any") or []
    excluded = cfg.get("excluded_any") or []
    tier_map_raw = cfg.get("source_authority_tier") or {}
    tier_map = {str(k).lower(): int(v) for k, v in tier_map_raw.items()}
    if not required or not tier_map:
        log.error("keywords.yml missing ai_ml_required_any or source_authority_tier")
        sys.exit(1)
    return {
        "required_any": [s.lower() for s in required],
        "excluded_any": [s.lower() for s in excluded],
        "tier_map": tier_map,
    }


def load_raw_items(date_str: str) -> list[dict]:
    """Read data/raw/<date>.jsonl. Return [] if file missing."""
    path = DATA_RAW_DIR / f"{date_str}.jsonl"
    if not path.exists():
        log.warning("raw file not found at %s; nothing to filter", path)
        return []
    items: list[dict] = []
    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except Exception as e:
                log.warning("malformed raw line %d: %s", lineno, e)
    return items


def load_posted_history(now_utc: dt.datetime) -> tuple[set[str], list[set[str]]]:
    """Read posted.jsonl. Return (url_hashes_30d, title_token_sets_7d)."""
    if not DATA_POSTED_FILE.exists():
        log.info("posted history empty — bootstrapping fresh")
        return set(), []
    cutoff_url = now_utc - dt.timedelta(days=POSTED_DEDUP_URL_DAYS)
    cutoff_title = now_utc - dt.timedelta(days=POSTED_DEDUP_TITLE_DAYS)
    url_hashes: set[str] = set()
    title_token_sets: list[set[str]] = []
    with DATA_POSTED_FILE.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception as e:
                log.warning("posted.jsonl line %d unparseable, skipping: %s", lineno, e)
                continue
            posted_at = parse_iso(row.get("posted_at"))
            if posted_at is None:
                continue
            if posted_at >= cutoff_url:
                uh = row.get("url_hash") or ""
                if uh:
                    url_hashes.add(uh)
            if posted_at >= cutoff_title:
                title = row.get("title") or ""
                tokens = tokenize_title(title)
                if tokens:
                    title_token_sets.append(tokens)
    return url_hashes, title_token_sets


# ============================================================================
# Hard filters (each returns (passed: bool, reason: str|None))
# ============================================================================

def check_freshness(item: dict, now_utc: dt.datetime, tier: int | None) -> tuple[bool, str | None, float | None]:
    """Drop if posted_at older than threshold (tier-1 gets longer window).

    Drop reasons are bucketed (`too_old`, `way_too_old`) so the summary stays
    readable — embedding the exact hours produces 100s of unique reasons.
    """
    posted_at = parse_iso(item.get("posted_at")) or parse_iso(item.get("ingested_at"))
    if posted_at is None:
        return False, "no_timestamp", None
    hours = (now_utc - posted_at).total_seconds() / 3600.0
    threshold = FRESHNESS_HOURS_TIER1 if tier == 1 else FRESHNESS_HOURS_DEFAULT
    if hours > threshold:
        bucket = "too_old" if hours <= 24 * 7 else "way_too_old_gt_7d"
        return False, bucket, hours
    if hours < 0:
        # future-dated item (clock skew or test fixture). Accept but flag.
        log.debug("future-dated item, freshness=%.1fh, id=%s", hours, item.get("id"))
    return True, None, hours


def lookup_tier(item: dict, tier_map: dict[str, int]) -> int | None:
    """Tier from source_handle. Unknown handle → None (caller drops with warn)."""
    handle = normalize_handle(item.get("source_handle"))
    if not handle:
        return None
    return tier_map.get(handle)


def check_keyword_gate(item: dict, required_any: list[str], tier: int | None) -> tuple[bool, str | None]:
    """≥1 substring from required_any in (title + body), lower-cased.
    arXiv (tier 4) skips this gate per design doc §Hard-filter pipeline."""
    if tier == 4:
        return True, None
    blob = f"{item.get('title') or ''} {item.get('body') or ''}".lower()
    if not any(term in blob for term in required_any):
        return False, "no_ai_ml_keyword"
    return True, None


def check_excluded(item: dict, excluded_any: list[str]) -> tuple[bool, str | None]:
    """Crypto/finance veto: any match → drop."""
    blob = f"{item.get('title') or ''} {item.get('body') or ''}".lower()
    for term in excluded_any:
        if term in blob:
            return False, f"excluded_term:{term}"
    return True, None


def check_url_dedup(item: dict, posted_url_hashes: set[str]) -> tuple[bool, str | None]:
    """Drop if url_hash matches a posted item from last 30d."""
    uh = url_hash(item.get("url") or "")
    if uh and uh in posted_url_hashes:
        return False, "posted_history_url_match"
    return True, None


def check_title_jaccard(item: dict, posted_title_sets: list[set[str]]) -> tuple[bool, str | None, float]:
    """Drop if title-Jaccard ≥ threshold vs any posted title from last 7d."""
    title_tokens = tokenize_title(item.get("title") or "")
    if len(title_tokens) < JACCARD_TITLE_MIN_TOKENS:
        return True, None, 0.0
    top_sim = 0.0
    for posted_tokens in posted_title_sets:
        sim = jaccard(title_tokens, posted_tokens)
        if sim > top_sim:
            top_sim = sim
        if sim >= JACCARD_THRESHOLD:
            return False, "title_jaccard_match", sim
    return True, None, top_sim


# ============================================================================
# Scoring
# ============================================================================

def compute_prefilter_score(tier: int, freshness_hours: float, has_visual: bool, title: str) -> float:
    """Deterministic ranking signal. Tier 1 fresh-with-visual → ~7.5; arXiv → ~1-3."""
    tier_term = (5 - tier) * 1.0  # tier1→4, tier4→1
    freshness_term = max(0.0, 1.0 - (freshness_hours / FRESHNESS_HOURS_DEFAULT)) * 2.0
    visual_term = 1.0 if has_visual else 0.0
    title_len = len(title or "")
    tweet_shape = 0.5 if 80 <= title_len <= 280 else 0.0
    return round(tier_term + freshness_term + visual_term + tweet_shape, 3)


# ============================================================================
# Output writers
# ============================================================================

def build_filtered_item(
    item: dict,
    tier: int,
    freshness_hours: float,
    prefilter_score: float,
    has_visual: bool,
    near_dup_top: float,
) -> dict:
    """Schema per design doc §Schemas → filtered-item."""
    return {
        "id": item.get("id"),
        "source": item.get("source"),
        "source_handle": item.get("source_handle"),
        "url": item.get("url"),
        "title": item.get("title"),
        "body": clean_html(item.get("body"))[:BODY_TRUNCATE_CHARS] or None,
        "author": item.get("author"),
        "posted_at": item.get("posted_at"),
        "ingested_at": item.get("ingested_at"),
        "tier": tier,
        "freshness_hours": round(freshness_hours, 2),
        "prefilter_score": prefilter_score,
        "has_visual_signal": has_visual,
        "near_duplicate_top_jaccard": round(near_dup_top, 3),
    }


def write_filtered(date_str: str, items: list[dict]) -> Path:
    DATA_FILTERED_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_FILTERED_DIR / f"{date_str}.json"
    path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_rejected(date_str: str, rejections: list[dict]) -> Path:
    """Truncate-and-rewrite per run (fixes review C3 idempotency concern)."""
    DATA_REJECTED_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_REJECTED_DIR / f"{date_str}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for r in rejections:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def write_run_health(date_str: str, counters: dict[str, Any]) -> Path:
    RUN_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_run_date": date_str,
        "last_run_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "counters": counters,
    }
    RUN_HEALTH_FILE.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return RUN_HEALTH_FILE


# ============================================================================
# Main
# ============================================================================

def main():
    ap = argparse.ArgumentParser(description="ai-news-shorts prefilter (Layer 2)")
    ap.add_argument("--date",
                    default=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
                    help="Target date YYYY-MM-DD (default: today UTC)")
    ap.add_argument("--top-n", type=int, default=DEFAULT_TOP_N,
                    help=f"Cap final filtered list (default: {DEFAULT_TOP_N})")
    ap.add_argument("--dry-run", action="store_true",
                    help="Parse + filter but don't write any output files")
    ap.add_argument("--verbose", action="store_true",
                    help="Log every kept/dropped item")
    args = ap.parse_args()

    if args.verbose:
        log.setLevel(logging.DEBUG)

    date_str = args.date
    top_n = max(1, args.top_n)

    # Pin "now" once so every freshness computation in this run is consistent.
    now_utc = dt.datetime.now(dt.timezone.utc)
    log.info("Prefilter run: date=%s top_n=%d now_utc=%s dry_run=%s",
             date_str, top_n, now_utc.isoformat(), args.dry_run)

    keywords = load_keywords()
    raw_items = load_raw_items(date_str)

    if not raw_items:
        # Soft no-op: write empty filtered file so downstream sees explicit "nothing today".
        if not args.dry_run:
            write_filtered(date_str, [])
            write_run_health(date_str, {"raw_count": 0, "final_count": 0})
        log.info("No raw items for %s — wrote empty filtered file", date_str)
        return

    posted_url_hashes, posted_title_sets = load_posted_history(now_utc)
    log.info("Loaded %d posted URL hashes (30d) and %d title sets (7d)",
             len(posted_url_hashes), len(posted_title_sets))

    # Stage counters.
    raw_count = len(raw_items)
    counters = {
        "raw_count": raw_count,
        "passed_freshness": 0,
        "passed_tier": 0,
        "passed_keyword": 0,
        "passed_excluded": 0,
        "passed_dedup_url": 0,
        "passed_internal_dedup": 0,
        "passed_dedup_title": 0,
        "pre_cap_count": 0,
        "final_count": 0,
        "drops_by_reason": {},
        "unknown_handles": {},
    }
    rejections: list[dict] = []
    survivors: list[dict] = []
    seen_ids: set[str] = set()

    def reject(item: dict, reason: str) -> None:
        counters["drops_by_reason"][reason] = counters["drops_by_reason"].get(reason, 0) + 1
        rejections.append({
            "id": item.get("id"),
            "source_handle": item.get("source_handle"),
            "title": (item.get("title") or "")[:160],
            "reason": reason,
        })
        if args.verbose:
            log.debug("  - drop %s — %s — %s",
                      reason, item.get("source_handle"), (item.get("title") or "")[:60])

    for item in raw_items:
        try:
            # 1. Tier lookup (used by freshness + keyword gate, so do it first).
            tier = lookup_tier(item, keywords["tier_map"])
            if tier is None:
                handle = item.get("source_handle") or "<missing>"
                counters["unknown_handles"][handle] = counters["unknown_handles"].get(handle, 0) + 1
                reject(item, "unknown_source_handle")
                continue
            counters["passed_tier"] += 1

            # 2. Freshness.
            ok, reason, freshness_hours = check_freshness(item, now_utc, tier)
            if not ok:
                reject(item, reason or "freshness_unknown")
                continue
            counters["passed_freshness"] += 1

            # 3. Keyword gate (arXiv exempt).
            ok, reason = check_keyword_gate(item, keywords["required_any"], tier)
            if not ok:
                reject(item, reason or "keyword_gate")
                continue
            counters["passed_keyword"] += 1

            # 4. Crypto/finance exclusion.
            ok, reason = check_excluded(item, keywords["excluded_any"])
            if not ok:
                reject(item, reason or "excluded_term")
                continue
            counters["passed_excluded"] += 1

            # 5. Posted-history URL dedup.
            ok, reason = check_url_dedup(item, posted_url_hashes)
            if not ok:
                reject(item, reason or "posted_history_url_match")
                continue
            counters["passed_dedup_url"] += 1

            # 6. Today-internal dedup (defensive — ingest.py already dedups).
            iid = item.get("id") or ""
            if iid and iid in seen_ids:
                reject(item, "internal_duplicate_id")
                continue
            if iid:
                seen_ids.add(iid)
            counters["passed_internal_dedup"] += 1

            # 7. Title Jaccard vs last-7d posted titles.
            ok, reason, top_sim = check_title_jaccard(item, posted_title_sets)
            if not ok:
                reject(item, reason or "title_jaccard")
                continue
            counters["passed_dedup_title"] += 1

            # 8. Compute annotations + prefilter_score.
            assert freshness_hours is not None
            visual = has_visual_signal(item.get("title") or "", item.get("body") or "")
            score = compute_prefilter_score(tier, freshness_hours, visual, item.get("title") or "")
            survivors.append(build_filtered_item(
                item=item,
                tier=tier,
                freshness_hours=freshness_hours,
                prefilter_score=score,
                has_visual=visual,
                near_dup_top=top_sim,
            ))
            if args.verbose:
                log.debug("  + keep tier=%d score=%.2f — %s — %s",
                          tier, score, item.get("source_handle"), (item.get("title") or "")[:60])
        except Exception as e:
            log.warning("per-item error on id=%s: %s", item.get("id"), e)
            reject(item, f"exception:{type(e).__name__}")

    # Cap.
    counters["pre_cap_count"] = len(survivors)
    survivors.sort(key=lambda x: (-x["prefilter_score"], x["freshness_hours"]))
    final = survivors[:top_n]
    counters["final_count"] = len(final)

    # Drift warning: many unknown handles → operator should update keywords.yml.
    if len(counters["unknown_handles"]) >= 5:
        log.warning("Saw %d unique unknown source_handles. Update keywords.yml: %s",
                    len(counters["unknown_handles"]),
                    ", ".join(sorted(counters["unknown_handles"].keys())[:10]))

    # Write outputs.
    if not args.dry_run:
        filtered_path = write_filtered(date_str, final)
        rejected_path = write_rejected(date_str, rejections)
        health_path = write_run_health(date_str, counters)
    else:
        filtered_path = rejected_path = health_path = None

    # Summary.
    log.info("=" * 60)
    log.info("Prefilter complete (date: %s, dry-run: %s)", date_str, args.dry_run)
    log.info("Raw items in: %d", counters["raw_count"])
    log.info("Survived all filters: %d (pre-cap)", counters["pre_cap_count"])
    log.info("Final after cap (top-%d): %d", top_n, counters["final_count"])
    if counters["drops_by_reason"]:
        log.info("Drops by reason:")
        for reason, n in sorted(counters["drops_by_reason"].items(), key=lambda kv: -kv[1]):
            log.info("  %-40s %5d", reason, n)
    if args.dry_run:
        log.info("(dry-run — nothing written to disk)")
    else:
        log.info("Output: %s", filtered_path)
        log.info("Rejected log: %s", rejected_path)
        log.info("Run health: %s", health_path)


if __name__ == "__main__":
    main()
