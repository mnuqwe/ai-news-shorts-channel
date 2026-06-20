# Manual Posting & Feedback Layer
> Layer: 06-manual-posting-feedback | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **Design-only / deferred — none of this is built.** There is **no Notion queue, no Telegram digest, no Cloudflare R2, no weekly cron, and no `feedback_loop.py`** in the repo. As built, the "human surface" is the **Autopilot TUI Results screen** plus the local `output/autopilot/<id>/` directories; the operator opens the rendered file and posts manually. The analytics feedback loop described below is future work. See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §2 (the "unused / never built" row).

## Purpose

This layer is the **human-in-the-loop seam** where a fully automated authoring pipeline hands a publish-ready asset to a single human (the operator) who pastes it into Instagram Reels and YouTube Shorts on a phone, then closes the loop by feeding analytics back into the ranker and prompt few-shot store.

The operator has explicitly chosen **manual posting** for three reasons that are all rooted in anchor research:

1. **Cost.** Even the cheapest auto-poster (Buffer Essentials at $5/channel/mo, verified at buffer.com/pricing per anchor claim #18) is ~$10/mo for IG+YT. Postiz self-hosted is "free" but adds a Docker service to babysit (anchor claim #20). At 1–3 posts/day a human takes 5–10 minutes/day; the operator's hourly rate makes that cheaper than babysitting a poster's auth-token churn.
2. **ToS surface area.** The IG Graph API path needs a Business/Creator account, a Facebook page, and an app review for `instagram_business_content_publish` (anchor claim #14, verified at developers.facebook.com/docs/instagram-platform/content-publishing). The YT Data API needs a project audit before non-private uploads work for projects created after 2020-07-28 (anchor claim #17, verified at developers.google.com/youtube/v3/docs/videos/insert). Both audits are pass/fail gates the operator cannot afford to fail in week 1.
3. **Editorial gate.** Hand-posting forces a "is this on-brand?" pause before the post goes live. Given YouTube's Inauthentic Content rule effective 2025-07-15 (anchor claim #8, verified at support.google.com/youtube/answer/1311392) requires "meaningful difference" per video, the human gate is a cheap insurance policy against accidental YPP demonetization.

This layer therefore covers two things:

- **Queue UX**: where finished MP4 + caption + hashtags + music attribution + tracking link rest, and how the operator gets at them from a phone in <10 seconds.
- **Analytics feedback loop**: how the previous week's IG Insights and YouTube Studio numbers flow back into the ranker (Layer 03) and the drafting prompt (Layer 04) so the system gets smarter without the operator becoming a data engineer.

What this layer is **not**: it is not a scheduler, not a poster, not an auth-handler, not an analytics dashboard. It is a thin, durable, mostly-free integration layer that sits between the rendering layer and the human's thumb.

## Inputs / Outputs (contract)

**Upstream input (from Layer 05 — Render & Compose):**

```json
{
  "post_id": "ai-news-shorts-2026-06-06-arxiv-mamba2",
  "topic_id": "arxiv-2406.07887",
  "source": {
    "type": "arxiv",
    "url": "https://arxiv.org/abs/2406.07887",
    "creator_handle": "@_akhaliq"
  },
  "platform_variants": {
    "ig_reel": {
      "video_path": "/queue/2026-06-06/ig-reel.mp4",
      "duration_s": 27.4,
      "aspect": "9:16",
      "caption": "Mamba 2 just dropped...",
      "hashtags": ["#AI", "#machinelearning", "#arxiv", "#mamba"],
      "first_comment": "Paper: https://arxiv.org/abs/2406.07887 (link in bio for newsletter)"
    },
    "yt_short": {
      "video_path": "/queue/2026-06-06/yt-short.mp4",
      "duration_s": 27.4,
      "aspect": "9:16",
      "title": "Mamba 2 quietly beats Transformer at this task #Shorts",
      "description": "Mamba 2 just dropped...\n\nPaper: https://arxiv.org/abs/2406.07887\n\n#AI #machinelearning #shorts",
      "tags": ["AI", "machine learning", "mamba", "shorts"]
    }
  },
  "music": {
    "track": "Lo-Fi Drift",
    "license": "Uppbeat free tier",
    "attribution": "Music: Lo-Fi Drift via Uppbeat (uppbeat.io)"
  },
  "commentary_layer": {
    "type": "elevenlabs_voiceover",
    "script": "Mamba 2 just dropped and it's quietly beating Transformer on long-context retrieval. Here's why this matters.",
    "duration_s": 7.2
  },
  "ranker_score": 0.81,
  "draft_status": "ready_for_human_review"
}
```

**Downstream output (after operator posts):**

```json
{
  "post_id": "ai-news-shorts-2026-06-06-arxiv-mamba2",
  "posted_at_ig": "2026-06-06T08:14:00-07:00",
  "posted_at_yt": "2026-06-06T08:16:00-07:00",
  "ig_url": "https://instagram.com/reel/Cxxxx",
  "yt_url": "https://youtube.com/shorts/yyyyy",
  "operator_notes": "Tweaked first 3 words of caption — was too jargony.",
  "analytics_lookback_due": "2026-06-13"
}
```

**Feedback output (back into Layer 03 ranker + Layer 04 drafter):**

```json
{
  "post_id": "ai-news-shorts-2026-06-06-arxiv-mamba2",
  "captured_at": "2026-06-13T08:00:00-07:00",
  "ig": {"reach": 4210, "plays": 5103, "saves": 87, "shares": 41, "follows": 12},
  "yt": {"impressions": 9200, "views": 1810, "vtr": 0.197, "avg_view_duration_s": 18.2, "subs_gained": 4},
  "label": "top_quartile",
  "use_as_few_shot_example": true
}
```

The contract is intentionally append-only on both sides: the queue row is mutated only by the operator (status transitions); the analytics rows are time-series, never overwritten.

## Recommended primary stack

**Notion database with a Kanban view** (queued / posted / archived) + **Telegram bot for the daily 8am digest** + **weekly cron that pulls IG Insights + YT Analytics into a second Notion DB** + **a simple `feedback_loop.py` that turns the top-quartile rows into few-shot examples for the drafting prompt**.

**Why Notion as the queue:**

- Free for one user with unlimited blocks; the API is well-documented at developers.notion.com (UNVERIFIED current pricing — verify before launch). Mobile app on iOS/Android is genuinely good, including video preview.
- Native file attachments: a 5–15 MB MP4 attaches cleanly and downloads in 1 tap on iPhone; AirDrop or share-sheet to IG/YT works without leaving Notion.
- Database properties cover everything we need: title, status select, files, rich text (caption), multi-select (hashtags), URL (IG link, YT link), date (scheduled, posted), formula (days-since-post), relation (links to topic-source DB).
- Kanban view groups by status; calendar view groups by scheduled date; gallery view shows the video thumbnail. Three views, one DB.
- API supports automation from n8n, Python, or a 30-line Node script.

**Why Telegram bot as the trigger:**

- Free, no account needed beyond the operator's. `python-telegram-bot` library is mature.
- Push notification straight to the phone the operator will post from. No "open Notion, scroll, find today's queue" friction.
- Clickable Notion deep-link puts the operator one tap from the row.
- Falls back to email if the bot dies (acceptable degradation).

**Why a separate analytics DB rather than columns on the queue DB:**

- Time-series. A single post may need 1-day, 7-day, and 30-day snapshots. Putting that on the queue row turns it into a wide, ugly mess.
- The feedback-loop script reads the analytics DB by post_id join; it never touches the queue DB. Clean separation.

**Why feedback-loop as a Python script rather than n8n flow:**

- The transformation is "fetch top 10 posts by saves+shares ratio, pull their captions, format as few-shot block, write to a Notion 'few-shot examples' page that the drafter prompt-injects from." Easier in 80 lines of Python than a 14-node n8n graph.
- Runs as a weekly cron on the same VPS that hosts RSSHub + n8n (anchor mid-tier infrastructure).

**All-in cost:** $0 incremental. Notion free, Telegram free, the cron lives on the existing $5 VPS.

## Alternatives (and why not)

### Airtable

- **Pros:** cleaner mobile UX, slicker Kanban, Airtable Automations are first-class. The "Interface" feature is genuinely better than Notion views for an opinionated daily dashboard.
- **Cons:** Free tier is **1,000 records per base** and **2 GB attachments** (UNVERIFIED current limits — verify at airtable.com/pricing). At 3 posts/day the queue alone hits 1,000 in <12 months and forces an upgrade to **Team at ~$24/user/mo** (UNVERIFIED). The pipeline produces video files; 2 GB fills in ~140 posts. Airtable also rate-limits the API harder than Notion (UNVERIFIED — historical 5 req/sec/base).
- **Verdict:** **deferred.** Better UX, worse cost trajectory. Reconsider if Notion's video preview becomes annoying.

### GitHub repo + Issues + Releases

- **Pros:** truly free, version-controlled, infinite storage if you use Git LFS or release assets. Markdown captions are diff-able. CI hooks already exist.
- **Cons:** mobile UX is brutal. Downloading an MP4 from a GitHub release on iOS is 4 taps and a Safari "save to Files" detour. Captions need to be copied from Issue body which doesn't preserve formatting cleanly into IG. No native Kanban without Projects (which is decent but adds another surface).
- **Verdict:** **fallback only.** Use if Notion's terms change adversely or as a backup mirror.

### Local Markdown queue + Obsidian / iA Writer + Syncthing

- **Pros:** 100% offline, $0, no vendor lock-in, fast.
- **Cons:** the operator posts from a phone. Mac → phone sync of MP4s via Syncthing is workable but flaky on iOS due to background-execution limits. iCloud Drive is more reliable but pulls Apple in. No Kanban view in plain Markdown without a plugin. No "post status" at-a-glance.
- **Verdict:** **secondary.** Obsidian on Mac is great for the operator's own notes about each post, but bad as the canonical handoff queue.

### Google Drive folder + Google Sheets

- **Pros:** familiar, free, mobile-friendly.
- **Cons:** no Kanban without third-party add-ons; Sheets API is fine but lacks Notion's first-class file attachment + rich text. Drive video preview is good but downloading on iOS lands the file in Files.app, not Photos — adds a re-share step.
- **Verdict:** **viable but ugly.** Use if the operator already lives in Google Workspace.

### Trello

- **Pros:** purpose-built Kanban; mobile-first.
- **Cons:** file attachments capped at 10 MB free / 250 MB Premium (UNVERIFIED). Premium is $5/user/mo. Captions live as card descriptions which are markdown-ish but not great for IG copy-paste. API is fine.
- **Verdict:** **passable.** Notion does the same job for free and integrates better with the rest of the AI-news ecosystem the operator already uses.

### Slack channel + pinned messages

- **Pros:** real-time, mobile-friendly, free.
- **Cons:** not a database. No status tracking. Free tier deletes messages after 90 days (UNVERIFIED 2026 policy). Can't browse history, can't search by topic.
- **Verdict:** **rejected as primary.** Excellent as a notification channel alongside Telegram if the operator already uses Slack.

### Self-hosted alternatives — AppFlowy, Outline, NocoDB, Baserow

- **Pros:** truly free at scale, full data ownership.
- **Cons:** require maintenance. Operator goal is "spend time making content, not running infra." None has a polished mobile app on par with Notion.
- **Verdict:** **rejected.** The operational tax exceeds the SaaS-cost savings until ~$50/mo in equivalent SaaS, which this layer is nowhere near.

## Tool comparison table

| Tool | Cost/mo (1 user) | Mobile UX | Kanban | Video attach | API | Automation feasibility (1–5) | Setup effort (1–5) | Verdict |
|---|---|---|---|---|---|---|---|---|
| **Notion** | $0 | Good | Native | Yes, ~5 GB free (UNVERIFIED) | Yes | 5 | 2 | **PRIMARY** |
| Airtable | $0 free → $24/user paid (UNVERIFIED) | Excellent | Native | Yes, 2 GB free (UNVERIFIED) | Yes | 5 | 2 | Deferred |
| GitHub Issues + Releases | $0 | Poor | Projects (decent) | Via release/LFS | Yes (gh API, GraphQL) | 4 | 3 | Fallback |
| Local MD + Obsidian | $0 | Mediocre | Plugin | File link only | File-system | 3 | 2 | Secondary |
| Google Drive + Sheets | $0 | Good | Add-on | Yes, 15 GB free | Yes | 4 | 2 | Viable |
| Trello | $0 → $5/user | Excellent | Native | 10 MB free / 250 MB paid (UNVERIFIED) | Yes | 4 | 2 | Passable |
| AppFlowy / Outline / NocoDB self-host | $5–10/mo VPS | Varies | Yes | Yes | Yes | 3 | 4 | Rejected |
| Slack | $0 | Excellent | No | Yes 1 GB free (UNVERIFIED) | Yes | 3 | 1 | Rejected as primary |
| Telegram bot (notifier) | $0 | Excellent | n/a | Link only | Yes | 5 | 2 | **COMPANION** |

UNVERIFIED entries: every "free tier limit" above should be re-verified at the vendor pricing page on the day the operator commits, since SaaS limits drift quarterly.

## Detailed implementation

### Step 1 — Set up the Notion queue database

Create a Notion database called `ai-news-shorts-queue` with these properties:

| Property | Type | Notes |
|---|---|---|
| `Title` | Title | Auto-generated from `post_id` |
| `Status` | Select | `queued`, `ready`, `posted`, `archived`, `dropped` |
| `Scheduled date` | Date | Defaults to tomorrow 8am |
| `Posted at` | Date | Operator sets when posted |
| `Topic source` | Select | `arxiv`, `huggingface`, `reddit`, `tldr`, `rundown`, `twitter`, `other` |
| `Source URL` | URL | Link back to the originating tweet/paper |
| `IG video` | Files | The 9:16 MP4 |
| `YT video` | Files | Same MP4, only differs if title-card needs platform variant |
| `IG caption` | Text (rich) | Up to 2200 chars per IG docs (UNVERIFIED current) |
| `IG hashtags` | Multi-select | Picks from a controlled vocab |
| `YT title` | Text | <=100 chars per YT Studio (UNVERIFIED) |
| `YT description` | Text (rich) | <=5000 chars |
| `Music attribution` | Text | Required for Uppbeat free tier |
| `Commentary script` | Text | The voice-over text |
| `Commentary type` | Select | `elevenlabs`, `human_recorded`, `on_screen_text` |
| `Ranker score` | Number | From Layer 03 |
| `IG URL` | URL | Operator pastes after posting |
| `YT URL` | URL | Operator pastes after posting |
| `Notes` | Text | Free-form |
| `Days since post` | Formula | `dateBetween(now(), prop("Posted at"), "days")` |

Create three saved views:

- **Today** — filter `Scheduled date == today` and `Status == ready`. Group by nothing. Sort by `Ranker score` desc. This is what the operator opens on the phone.
- **Kanban** — group by `Status`. For weekly review.
- **Calendar** — group by `Scheduled date`. For 7-day visual planning.

### Step 2 — Pipeline writes into Notion

The render layer (Layer 05) writes a row using the Notion API. Minimal pseudocode:

```python
# notion_queue.py
import os, requests, mimetypes, pathlib

NOTION_TOKEN = os.environ["NOTION_TOKEN"]
QUEUE_DB_ID  = os.environ["QUEUE_DB_ID"]
H = {"Authorization": f"Bearer {NOTION_TOKEN}",
     "Notion-Version": "2022-06-28",
     "Content-Type": "application/json"}

def upload_file(path: str) -> str:
    """Returns a Notion-hosted file URL.
    Notion API doesn't allow direct upload via REST in 2026 (UNVERIFIED — re-check).
    Workaround: upload to S3 / R2 / Supabase storage, store the public URL.
    """
    # Pseudocode — replace with R2/S3 upload
    return f"https://r2.example.com/{pathlib.Path(path).name}"

def enqueue_post(post: dict) -> str:
    payload = {
        "parent": {"database_id": QUEUE_DB_ID},
        "properties": {
            "Title":           {"title": [{"text": {"content": post["post_id"]}}]},
            "Status":          {"select": {"name": "ready"}},
            "Scheduled date":  {"date": {"start": post["scheduled_for"]}},
            "Topic source":    {"select": {"name": post["source"]["type"]}},
            "Source URL":      {"url": post["source"]["url"]},
            "IG caption":      {"rich_text": [{"text": {"content": post["platform_variants"]["ig_reel"]["caption"]}}]},
            "YT title":        {"rich_text": [{"text": {"content": post["platform_variants"]["yt_short"]["title"]}}]},
            "YT description":  {"rich_text": [{"text": {"content": post["platform_variants"]["yt_short"]["description"]}}]},
            "Music attribution":{"rich_text": [{"text": {"content": post["music"]["attribution"]}}]},
            "Commentary script":{"rich_text": [{"text": {"content": post["commentary_layer"]["script"]}}]},
            "Commentary type":  {"select": {"name": post["commentary_layer"]["type"]}},
            "Ranker score":     {"number": post["ranker_score"]},
            "IG video":         {"files": [{"name": "ig.mp4",
                                              "type": "external",
                                              "external": {"url": upload_file(post["platform_variants"]["ig_reel"]["video_path"])}}]},
            "YT video":         {"files": [{"name": "yt.mp4",
                                              "type": "external",
                                              "external": {"url": upload_file(post["platform_variants"]["yt_short"]["video_path"])}}]},
        }
    }
    r = requests.post("https://api.notion.com/v1/pages", headers=H, json=payload, timeout=30)
    r.raise_for_status()
    return r.json()["id"]
```

UNVERIFIED — Notion's REST file-upload story has shifted; as of 2026 the safe assumption is "external URL only," so the pipeline must put MP4s on Cloudflare R2 (free 10 GB, $0.015/GB after) or Supabase Storage (free 1 GB) or Backblaze B2. The R2 path is the cheapest at scale.

### Step 3 — Telegram digest bot

Runs daily at the operator's chosen post-time minus 30 minutes (e.g., 7:30am local). Pulls today's `ready`-status rows from Notion, formats a single message, sends to the operator.

```python
# tg_digest.py
import os, requests, datetime
from textwrap import shorten

TG_TOKEN  = os.environ["TG_TOKEN"]
TG_CHAT   = os.environ["TG_CHAT_ID"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]
QUEUE_DB_ID  = os.environ["QUEUE_DB_ID"]

def fetch_today_queue():
    today = datetime.date.today().isoformat()
    body = {
        "filter": {"and": [
            {"property": "Status", "select": {"equals": "ready"}},
            {"property": "Scheduled date", "date": {"equals": today}}
        ]},
        "sorts": [{"property": "Ranker score", "direction": "descending"}]
    }
    r = requests.post(
        f"https://api.notion.com/v1/databases/{QUEUE_DB_ID}/query",
        headers={"Authorization": f"Bearer {NOTION_TOKEN}",
                 "Notion-Version": "2022-06-28"},
        json=body, timeout=30)
    return r.json()["results"]

def build_msg(rows):
    if not rows:
        return "No posts queued for today. Pipeline may need attention."
    lines = [f"AI News Shorts — {len(rows)} posts ready for {datetime.date.today():%a %b %d}", ""]
    for i, row in enumerate(rows, 1):
        p = row["properties"]
        title  = p["Title"]["title"][0]["plain_text"]
        cap    = p["IG caption"]["rich_text"][0]["plain_text"]
        score  = p["Ranker score"]["number"] or 0
        page   = f"https://notion.so/{row['id'].replace('-', '')}"
        lines += [f"{i}. {title}  (score {score:.2f})",
                  f"   {shorten(cap, 120)}",
                  f"   Open: {page}", ""]
    lines += ["When done with each post:",
              "  - paste IG/YT URLs into the row",
              "  - flip Status to `posted`"]
    return "\n".join(lines)

def send(msg):
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                  json={"chat_id": TG_CHAT, "text": msg, "disable_web_page_preview": True},
                  timeout=15)

if __name__ == "__main__":
    send(build_msg(fetch_today_queue()))
```

Cron: `30 7 * * * /usr/bin/python3 /opt/ai-news/tg_digest.py >> /var/log/tg_digest.log 2>&1`

### Step 4 — Posting workflow (the operator's 8am ritual)

1. Phone buzzes at 7:30am with the Telegram digest.
2. Operator taps the first Notion link → row opens in Notion app.
3. Read caption + commentary script. Tweak first line if it's too jargony (this is the Inauthentic-Content firewall — the human ensures the post passes the "meaningful difference" test from anchor claim #11).
4. Long-press IG video attachment in Notion → "Save to Photos."
5. Open IG → new Reel → pick from Photos → paste caption from Notion (long-press the caption field → Copy in Notion → paste in IG) → add first comment (paper link + bio CTA) → publish.
6. Long-press YT video attachment → "Save to Photos."
7. Open YT app → upload Short → paste title and description → publish.
8. Back to Notion → paste IG URL + YT URL into the row → flip Status to `posted` → set `Posted at` to now.
9. Repeat for posts 2 and 3.

Total time: 5–10 minutes/day for 3 posts. The bottleneck is YT's slow upload on cellular; on Wi-Fi it's closer to 5.

### Step 5 — Analytics ingestion (weekly cron)

Two ingestion paths, run every Sunday at 8am:

**Instagram** — three options:
- **Manual CSV export** (T0). Operator opens IG Insights weekly, exports past 7 days, drops the CSV in a Notion attachment. Zero infra. Loses fidelity (no per-post breakdown). Fine for the first 4 weeks.
- **Meta Graph API `/{ig-user-id}/media` + `/{media-id}/insights`** (T1). Free. Requires Business or Creator account (anchor claim #14). Permissions: `instagram_basic` + `pages_read_engagement` + `instagram_manage_insights`. Returns reach, impressions, saves, shares, plays, video_views per post. **VERIFIED via developers.facebook.com/docs/instagram-platform/insights** as a primary doc, but specific 2026 metric availability UNVERIFIED — re-check before launch.
- **3rd-party (Metricool free tier, Iconosquare trial, NotJustAnalytics)** (T1.5). Adds dependency; not justified for a solo operator.

**YouTube** — two options:
- **YouTube Studio CSV export** (T0). 30-second weekly task. Adequate.
- **YouTube Analytics API `reports.query`** (T1). Free. OAuth scope: `yt-analytics.readonly`. Standard report dimensions: `video`; metrics: `views,estimatedMinutesWatched,averageViewDuration,subscribersGained,likes,shares`. **VERIFIED at developers.google.com/youtube/analytics**.

**Recommended path for T0–T2 months:** manual CSV both, dropped into a `weekly-analytics` Notion DB. Operator spends 5 minutes Sunday morning. The cost of building the API ingestion is 4–6 hours of engineering vs. 4 hours/year of manual export — wait until there are 60+ posts before automating.

**T2 onwards (90+ posts)** — switch to API ingestion. Pseudocode:

```python
# weekly_pull.py
def pull_ig():
    # 1. Get media list since last run
    media = fb_get(f"/{IG_USER_ID}/media",
                   fields="id,permalink,caption,timestamp",
                   since=last_run_iso)
    for m in media:
        ins = fb_get(f"/{m['id']}/insights",
                      metric="impressions,reach,saved,shares,plays,video_views,total_interactions")
        upsert_to_notion(post_id_from_caption(m['caption']),
                          platform="ig", **flatten(ins))

def pull_yt():
    body = {
      "ids": "channel==MINE",
      "startDate": last_run_date, "endDate": today,
      "metrics": "views,estimatedMinutesWatched,averageViewDuration,subscribersGained,likes,shares",
      "dimensions": "video",
      "sort": "-views"
    }
    rows = yt_analytics.reports().query(**body).execute()["rows"]
    for r in rows:
        upsert_to_notion(post_id_from_yt_video(r[0]),
                          platform="yt", views=r[1], avg_view_duration_s=r[3], subs=r[4])
```

Cron: `0 8 * * 0 /usr/bin/python3 /opt/ai-news/weekly_pull.py`

### Step 6 — Feedback loop into ranker + drafter

The feedback loop is the **whole point** of having analytics at all. Without it, the ranker keeps making the same mistakes.

```python
# feedback_loop.py — runs Sunday 9am after weekly_pull
import statistics, json

def label_posts():
    rows = notion_query("analytics-db", filter={"days_since_post": ">= 7"})
    # Composite engagement score weights what IG distribution rewards (anchor §6.1):
    # saves and shares matter more than likes for IG distribution algo (UNVERIFIED 2026 weight).
    def score(r):
        ig = r["ig"]; yt = r["yt"]
        return ((ig["saves"] + 2*ig["shares"]) / max(ig["reach"], 1)) + (yt["vtr"] * 0.5)
    scored = sorted([(score(r), r) for r in rows], key=lambda x: -x[0])
    n = len(scored)
    for i, (s, r) in enumerate(scored):
        if i < n*0.25: label = "top_quartile"
        elif i > n*0.75: label = "bottom_quartile"
        else: label = "middle"
        notion_update(r["id"], {"Label": label, "Composite score": s})

def export_few_shots():
    top = notion_query("analytics-db",
                       filter={"label": "top_quartile"}, limit=10)
    examples = [{
        "topic": r["topic_source"], "caption": r["ig_caption"],
        "title":  r["yt_title"], "commentary": r["commentary_script"],
        "metrics": {"saves": r["ig"]["saves"], "shares": r["ig"]["shares"], "vtr": r["yt"]["vtr"]}
    } for r in top]
    # Drafter (Layer 04) reads this file at prompt-construction time
    with open("/opt/ai-news/few_shot_top.json", "w") as f:
        json.dump(examples, f, indent=2)

def downweight_topics():
    bot = notion_query("analytics-db",
                       filter={"label": "bottom_quartile"}, limit=20)
    topic_counts = {}
    for r in bot:
        t = r["topic_source"]; topic_counts[t] = topic_counts.get(t,0)+1
    # Ranker (Layer 03) reads this file when assigning topic priors
    with open("/opt/ai-news/topic_downweights.json", "w") as f:
        json.dump(topic_counts, f, indent=2)

if __name__ == "__main__":
    label_posts(); export_few_shots(); downweight_topics()
```

Drafter reads `few_shot_top.json` and injects it into the prompt as: *"Here are 10 examples of captions/scripts that performed well in the past 30 days. Match this energy and structure."* Ranker reads `topic_downweights.json` and subtracts a small log-odds penalty (e.g., -0.1 per recent bottom-quartile occurrence) from any candidate matching those topic sources for the next 14 days.

### Step 7 — KPI dashboard (Notion or Sheets)

Weekly metrics the operator should glance at every Sunday:

| KPI | Definition | Target T0 (week 1–4) | Target T1 (week 5–12) | Target T2 (week 13+) |
|---|---|---|---|---|
| Posts published | Count where Status=posted | 14/wk (2/day × 7) | 21/wk (3/day) | 21/wk |
| Total IG reach | Sum reach | 2K/wk | 20K/wk | 100K/wk |
| Total YT impressions | Sum impressions | 5K/wk | 50K/wk | 250K/wk |
| Avg VTR (YT Shorts) | views/impressions | >25% | >30% | >35% |
| Saves+shares per post (IG) | absolute | >5 | >25 | >75 |
| Follower delta (IG) | net new followers | +25/wk | +200/wk | +1000/wk |
| Subs delta (YT) | net new subs | +25/wk | +200/wk | +1000/wk |
| Newsletter subs from CTA | tracked via UTM in bio link | +10/wk | +50/wk | +500/wk |
| Manual posting time | minutes/day, self-reported | <15 | <12 | <10 (else automate) |

The "manual posting time" KPI is the upgrade trigger from anchor §7.1: if it ever sustains >30 minutes/day, switch to Buffer Essentials at $5/channel/mo (anchor claim #18) or self-host Postiz (anchor claim #20). Both paths are documented in the Cost Ladder below.

### Step 8 — UTM and link tracking

Every post that has a CTA to the newsletter must use a UTM-tagged link. Bio link is one URL, so use a redirector:

- **Bitly free** — 10 links/mo (UNVERIFIED). Tight.
- **dub.co self-hosted or free** — open source, generous free tier (UNVERIFIED).
- **Self-hosted Yourls on the existing $5 VPS** — best for cost.

UTM template: `?utm_source={ig|yt}&utm_medium=shorts&utm_campaign=daily&utm_content={post_id}`. Google Analytics 4 (free) on the newsletter landing page closes the loop. UNVERIFIED: GA4 still exists and free in 2026.

### Concrete code/config snippets

**Sample Notion DB schema (copy-pasteable JSON for the Notion API `databases.create` endpoint):**

```json
{
  "parent": {"type": "page_id", "page_id": "REPLACE_WITH_PARENT_PAGE_ID"},
  "title": [{"type": "text", "text": {"content": "ai-news-shorts-queue"}}],
  "properties": {
    "Title": {"title": {}},
    "Status": {"select": {"options": [
      {"name": "queued",   "color": "gray"},
      {"name": "ready",    "color": "blue"},
      {"name": "posted",   "color": "green"},
      {"name": "archived", "color": "default"},
      {"name": "dropped",  "color": "red"}]}},
    "Scheduled date":   {"date": {}},
    "Posted at":        {"date": {}},
    "Topic source":     {"select": {"options": [
      {"name": "arxiv"}, {"name": "huggingface"}, {"name": "reddit"},
      {"name": "tldr"},  {"name": "rundown"},     {"name": "twitter"}, {"name": "other"}]}},
    "Source URL":       {"url": {}},
    "IG video":         {"files": {}},
    "YT video":         {"files": {}},
    "IG caption":       {"rich_text": {}},
    "IG hashtags":      {"multi_select": {"options": [
      {"name": "#AI"}, {"name": "#machinelearning"}, {"name": "#LLM"},
      {"name": "#openai"}, {"name": "#anthropic"}, {"name": "#arxiv"},
      {"name": "#opensource"}, {"name": "#shorts"}]}},
    "YT title":         {"rich_text": {}},
    "YT description":   {"rich_text": {}},
    "Music attribution":{"rich_text": {}},
    "Commentary script":{"rich_text": {}},
    "Commentary type":  {"select": {"options": [
      {"name": "elevenlabs"}, {"name": "human_recorded"}, {"name": "on_screen_text"}]}},
    "Ranker score":     {"number": {"format": "number"}},
    "IG URL":           {"url": {}},
    "YT URL":           {"url": {}},
    "Notes":            {"rich_text": {}},
    "Days since post":  {"formula": {"expression": "if(empty(prop(\"Posted at\")), 0, dateBetween(now(), prop(\"Posted at\"), \"days\"))"}}
  }
}
```

**Sample Telegram digest message format:**

```
AI News Shorts — 3 posts ready for Sat Jun 06

1. ai-news-shorts-2026-06-06-arxiv-mamba2  (score 0.81)
   Mamba 2 just dropped and it's quietly beating Transformer on long-context retrieval...
   Open: https://notion.so/abc123def456

2. ai-news-shorts-2026-06-06-anthropic-claude47  (score 0.74)
   Anthropic released Claude 4.7 with stronger memory tools. Here's what's actually new...
   Open: https://notion.so/abc123def457

3. ai-news-shorts-2026-06-06-hf-paper-router  (score 0.62)
   New paper from HF Daily: routing inside MoEs that beats expert-choice...
   Open: https://notion.so/abc123def458

When done with each post:
  - paste IG/YT URLs into the row
  - flip Status to `posted`
```

**Sample weekly KPI Slack/Telegram digest:**

```
Week 23 — AI News Shorts

Posted: 19 / 21 (90%)
IG reach:        18,400  (+12% wow)
YT impressions:  41,000  (+8% wow)
Avg YT VTR:      31.2%   (target >30%)
Saves+shares/IG: 28      (target >25)
Followers IG:    +156    (target +200)
Subs YT:         +220    (target +200)
Newsletter:      +44     (target +50)

Top post: arxiv-mamba2  (saves 87, shares 41)
Bottom:   reddit-locallama-rant  (reach 320, saves 2)

Posting time: 9 min/day avg (well under 30 min auto-trigger)

Top quartile this week → fed back into drafter few-shots.
```

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

### Tier 0 — Validate the format (months 1–2). $0 incremental.

- Notion free workspace. Telegram free. Cron on the existing $5 VPS already in the budget tier.
- **Manual analytics export** (CSV from IG Insights + YT Studio, weekly).
- **Manual feedback loop** — operator copy-pastes top-3 captions into a "few-shot examples" Notion page that the drafter reads.
- **Manual UTM** — short links via free dub.co or yourls.

### Tier 1 — Light automation (months 3–6). +$0–5/mo.

- Cloudflare R2 free tier (10 GB) for video file hosting; ~$0/mo unless library exceeds 10 GB.
- API-based analytics ingestion (IG Graph API + YT Analytics API). $0.
- Automated feedback loop (`feedback_loop.py` weekly). $0.
- Optional: Notion Plus tier ($10/mo, UNVERIFIED 2026 price) if free becomes constraining due to DB size.

### Tier 2 — Switch to scheduled posting (only when manual >30 min/day OR >5 posts/day). +$10–60/mo.

- **Buffer Essentials**, $5/ch/mo × 2 = $10/mo (anchor claim #18, VERIFIED). IG Reels + YT Shorts auto-publish supported. Simplest.
- **Postiz self-hosted** — $0 software + ~$5–10 VPS (anchor claim #20, AGPL-3.0 VERIFIED). RSS auto-posting requires Team tier in SaaS but is bundled in self-host.
- **Postiz SaaS Team** — $39/mo (anchor claim #21, VERIFIED). Adds RSS auto-poster which lets the pipeline write a row and Postiz picks it up.
- **Direct Graph API + YT Data API** — $0 ongoing but ~10–20 hours of engineering + audit risk (anchor claim #17 — pre-2020-07-28-cutoff projects need approval before non-private uploads work).

### Total realistic monthly cost for this layer

| Tier | This layer cost | What changes |
|---|---|---|
| T0 | $0 | Notion free, Telegram free, manual analytics |
| T1 | ~$2 (R2 maybe) | API analytics, automated feedback |
| T2 | $10–39 | Auto-poster (Buffer or Postiz Team) |

Cumulative project cost stays inside anchor §7.1 budget tier (~$26/mo) at T0–T1 because this layer adds essentially nothing.

## Decision matrix

| Question | T0 (validate) | T1 (1K–5K followers) | T2 (5K+ or >5 posts/day) |
|---|---|---|---|
| Queue tool | Notion | Notion | Notion |
| Notification | Telegram bot | Telegram bot | Telegram + Slack mirror |
| Posting | Manual | Manual | Auto (Buffer or Postiz) |
| Analytics | Manual CSV export | API ingestion | API ingestion + alert thresholds |
| Feedback loop | Manual top-3 copy-paste | Weekly cron | Weekly cron + nightly anomaly check |
| Video hosting | Notion attachments | R2 (free 10 GB) | R2 paid tier |
| Link tracking | Free dub.co | Self-hosted Yourls | Self-hosted Yourls + GA4 |
| Cost/mo for this layer | $0 | ~$2 | ~$15–40 |
| Operator time/day | 5–10 min | 8–12 min | <2 min (audit only) |

**Upgrade triggers (the only thing that should move the operator off Tier T to Tier T+1):**

- T0 → T1: ≥30 posts in DB, or operator manually feeding back top-performers >2 weeks in a row.
- T1 → T2: posting time sustained >30 min/day, or accounts cross 5K followers each, or post cadence ≥5/day.

Do **not** upgrade prematurely. Anchor §7.1 explicitly notes that scheduler costs drop out for manual posting; the savings compound.

## Failure modes and mitigations

| Failure | Symptom | Probability | Impact | Mitigation |
|---|---|---|---|---|
| **Operator forgets to post** | Status=ready rows pile up; cadence drops | Medium | Ranking algos punish gaps | Telegram daily digest + Sunday "missed posts this week" digest. After 3 missed days, escalate via second channel (email). |
| **Queue goes stale** | All ready posts >2 days old; topics no longer fresh | Medium | Engagement drops; "AI news" loses news-ness | Auto-archive rule: Status=ready AND age >48h → flip to `dropped`, fire alert. Re-run drafter on fresher topics. |
| **Notion DB hits free-tier ceiling** | New page creates fail | Low (years out) | Pipeline write failures | Monitor row count weekly. Plan archive-to-S3 path before hitting. Or upgrade to Plus. |
| **Notion API rate limits** | 429s on bulk writes | Low | Pipeline backs up | Retry with exponential backoff; batch writes; cap to 3 writes/s. |
| **Mobile attachment download fails** (huge MP4 over cellular) | Operator can't get video onto phone | Medium | Skips post | Cap MP4 size at 25 MB in render layer. Use R2 + share-link instead of native attachment if persistent. |
| **Caption copy-paste loses formatting** | Line breaks collapse | High (Notion ↔ IG quirk) | Caption looks bad | Provide a single-line caption variant; train operator to "Copy as plain text" via long-press. |
| **Operator posts to wrong account** | Personal IG instead of brand IG | Low | Brand confusion | Add account-handle prefix to first line of caption ("@ainewsshorts —"); operator sees mismatch immediately. |
| **Analytics API auth expires** | Weekly cron silently fails | Medium | Feedback loop stops; ranker drifts | Heartbeat: cron writes `last_success.txt` with timestamp; daily health check pings if older than 8 days. |
| **Top-quartile labeling overweights one platform** | Drafter copies YT-only style into IG | Medium | IG performance degrades | Compute composite score per platform separately; emit two few-shot files. |
| **Few-shot examples become a feedback echo chamber** | Drafter outputs converge to one tone | Medium-High | Audience fatigue | Cap examples at 10, rotate weekly, mix in 2–3 "exploration" examples (medium-quartile, high novelty). |
| **CTAs stop tracking** | UTM links break, GA4 misconfigured | Medium | Newsletter signups un-attributable | Weekly check: post a known-good test link, verify it appears in GA4 and the analytics DB. |
| **Posting from phone violates ToS** | Account flagged | Very low for human posting; high for emulator/auto-poster on personal account | Account loss | The whole reason this is manual. Don't ever pipe through a non-Graph-API auto-poster. |
| **YT Inauthentic Content takedown / YPP suspension** | YPP revoked or videos demonetized | Medium without commentary; low with proper voiceover (anchor claims #8–11) | Lost monetization path | Operator gate is the firewall. Check on every post: does the original commentary make this "meaningfully different"? Random spot-audit by a friend monthly. |
| **DMCA on tweet screenshot** | Single video taken down | Low (anchor §3.3) | Per-post loss | Always credit OP on-screen + in caption. Honor takedowns immediately. Don't compile multiple tweets in one video (anchor claim #11 forbids social-media compilations for monetization). |
| **Music Content ID claim** | Revenue diverted on YT | Low if Uppbeat/Epidemic only | Lost revenue per claim | Never copyrighted music. Stick to anchor §3.4 safe list (Uppbeat, Epidemic Sound, YT Audio Library). Keep license receipts in a Notion DB. |
| **Pipeline writes corrupt rows** | Captions truncated, video links broken | Low | Operator confused | Validation step in `enqueue_post`: assert caption ≤2200 chars (UNVERIFIED 2026 IG limit), title ≤100 chars, video URL HEAD returns 200. Fail loudly. |

## Open questions

1. **Notion file-attachment 2026 reality.** UNVERIFIED whether the API allows direct multipart upload yet, or whether external URLs remain the only path. Decision: build for external-URL (R2) first; switch to direct upload if/when it ships.
2. **IG composite score weights.** UNVERIFIED current 2026 IG ranking signals. Anchor §6.1 implies saves and shares dominate distribution but doesn't give weights. Empirically tune over the first 60 days using actual reach response.
3. **Telegram vs. iOS Reminders vs. Apple Shortcuts** for the morning trigger. Telegram wins on cross-platform but adds a third-party dependency. Apple Shortcuts could pull from Notion API directly with a single tap. Operator preference, not architecture.
4. **Whether to maintain a "few-shot exploration" set** that's deliberately *not* top-quartile, to prevent prompt-collapse. Likely yes — see failure mode "echo chamber" — but the right ratio (e.g., 7 top + 3 exploration) is empirical.
5. **CTA placement** — first comment vs. caption end vs. on-screen overlay. UNVERIFIED which performs best for newsletter signup. Run a 4-week A/B at T1.
6. **Manual-posting time budget honesty.** Operator should self-report, but 5–10 min/day is a guess based on a steady cadence. If reality is 20 min/day from week 1, the upgrade trigger pulls in.
7. **Newsletter platform choice** (Beehiiv vs. Substack vs. Kit). Anchor §6.1 names Beehiiv, but cost-aware comparison TBD. Affects this layer because the bio-link redirect endpoint depends on it.
8. **Whether to log per-post operator commentary as training data.** If the operator tweaks captions before posting, those edits are gold for fine-tuning the drafter. Capture them via a `caption_edited` flag and a `final_caption` field. Adds complexity but is a long-term asset.
9. **Disaster recovery** — if Notion goes down, where's the queue? Daily JSON export of the queue DB to GitHub repo as a backup, ~30 lines of cron. Not in MVP but should land by month 2.
10. **Multi-account future** — when the operator runs IG + YT + a backup IG account, does each account get its own queue DB or a single DB with an "account" property? Property-based scales further; recommend that from day 1 even though only one account exists at T0.

