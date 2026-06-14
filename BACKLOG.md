# Backlog

Items to address — newest at top.

## Ranking / Discovery

- [ ] Rank candidates by content-niche relevance (not just virality/engagement) — configurable per-channel so the product generalizes beyond BinaryFeed

## Pipeline / Scraping

- [ ] Add daily canary test: scrape one known subreddit, assert `len(posts) > 0`, alert on failure
- [ ] Fallback to Reddit JSON API (`/r/{sub}/hot.json`) — no Playwright needed, use as fast-path
- [ ] Replace fixed 5s wait with `wait_for_selector("shreddit-post")` for adaptive hydration timing
- [ ] Switch from regex to `page.query_selector_all("shreddit-post")` + `.get_attribute()` for robustness
- [ ] Handle `shreddit-post` variant 2 (uses `author-name`, no `post-title`) — currently silently dropped

## TUI / UX

- [ ] Commit `autopilot_demo.py` improvements as they come up

## Assets / Branding

- [ ] Drop BinaryFeed logo PNG into `assets/brands/binaryfeed/logo.png`

## Renderer

- [ ] `cd renderer && npm install` — hyperframes not installed yet for real renders
