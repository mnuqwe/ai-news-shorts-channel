---
description: Run today's AI news ingestion and summarize candidates for ranking
---

Run the ingest script in the ai-news-shorts-channel repo:

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && ./scripts/ingest.sh --tier=all
```

Then read the resulting `data/raw/$(date +%F).jsonl` file and produce a structured digest:

## Summary

- **Total items ingested today:** N (vs. previous days for context)
- **Breakdown by source type:** counts per source (x, arxiv, reddit, hf, rss, yt, hn, gh, ph, newsletter)
- **Sources that returned 0 items:** flag any — likely RSSHub route broken or feed dead

## Top 5 freshest

For each, show:
- Title (max 80 chars)
- Source handle
- Posted-at timestamp
- URL

## Top 3 candidates worth ranking next

Apply quick judgment:
- **Authoritativeness:** official company > top-researcher X > newsletter > Reddit > arXiv preprint
- **Recency:** prefer last 24 hours
- **Visual potential:** does it have a screenshot-worthy core (model release, benchmark chart, demo)?
- **Originality angle:** is there an obvious "why this matters" take?

For each candidate, write 1–2 sentences on why it's a good post candidate. Don't actually rank or draft — that's the next step (`/rank-today`).

## Health flags

- Any source that hasn't returned items in 7+ days → flag for investigation (RSSHub Twitter route might have broken; cookie might have expired)
- Pull `data/source_health.json` and report any handle whose `last_success_ts` is stale

End with: "Next step: open the file at `data/raw/$(date +%F).jsonl` to review, or run `/rank-today` when ready."
