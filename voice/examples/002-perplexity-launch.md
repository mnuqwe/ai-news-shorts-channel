# Example 002 — Perplexity ships Nemotron 3 Ultra

Tier-1 product launch. Demonstrates: refusing the press-release framing, reframing a launch as a buyer-side question, single staked opinion on the *bundling* angle (not the model itself).

## Input (ranked-item from Layer 2)

```json
{
  "id": "1a4805c2bd2e3410884dbc8c7aadaff9",
  "source": "x",
  "source_handle": "@perplexity_ai",
  "url": "https://x.com/perplexity_ai/status/2062976272436002825",
  "title": "Nemotron 3 Ultra is now available for Pro and Max subscribers on Perplexity and Computer. It's @nvidia's new open model built for long-running agents.",
  "body": "Nemotron 3 Ultra is now available for Pro and Max subscribers on Perplexity and Computer. It's @nvidia's new open model built for long-running agents.",
  "posted_at": "2026-06-05T19:14:06+00:00",
  "tier": 1,
  "freshness_hours": 35.98,
  "prefilter_score": 6.001,
  "score": 7.5,
  "reason": "Tier-1 launch tying Nvidia's open agent model to Perplexity's paid tiers; the bundling angle is the sharper wedge than the model itself.",
  "originality_angle": "Frame as 'paid-tier model access becomes the competitive surface' — the model is the loss-leader, the subscription is the product.",
  "recommended_commentary_seed": "Nemotron 3 Ultra is the news, but the real signal is Perplexity gating an Nvidia-built open model behind Pro and Max. Subscriptions are the new differentiation surface.",
  "suggested_format": "single_screenshot",
  "inauthentic_content_risk": "low"
}
```

## Output (script.json)

```json
{
  "draft_id": "draft_2026-06-06_1a4805c2",
  "item_id": "1a4805c2bd2e3410884dbc8c7aadaff9",
  "source_url": "https://x.com/perplexity_ai/status/2062976272436002825",
  "source_handle": "@perplexity_ai",
  "headline": "Nemotron 3 goes paywall",
  "commentary_line": "Nvidia built it open, Perplexity put it behind Pro and Max — the subscription tier is the new differentiation surface.",
  "voiceover_script": "Perplexity just turned on Nemotron 3 Ultra for its Pro and Max subscribers. Nvidia built the model and calls it open, designed for long-running agents. Notice what's actually happening here. The model is technically open. The access is gated. If you're not on a paid tier, you don't touch it through Perplexity. This is the pattern to watch in 2026: open weights are the loss-leader, the paid subscription is the product. The model isn't the moat anymore. The bundle is. Source linked. Decide for yourself.",
  "voiceover_duration_sec": 36,
  "body": [
    "Nemotron 3 Ultra now on Perplexity",
    "Pro and Max tiers only",
    "Built by Nvidia, called open",
    "Open weights, gated access",
    "The bundle is the moat"
  ],
  "hook": "An open model just went behind a paywall.",
  "cta": "Source linked. Decide for yourself.",
  "on_screen_text": [
    "Nemotron 3 goes paywall",
    "Source: @perplexity_ai",
    "Pro and Max only",
    "Bundle > model"
  ],
  "caption_ig": "Perplexity turned on Nvidia's Nemotron 3 Ultra for Pro and Max subscribers. The model is technically open. The access is gated. This is the pattern to watch in 2026 — open weights are the loss-leader, the paid subscription is the product. The model isn't the moat anymore. The bundle is. Source linked. #AI #AINews #LLM #ModelRelease #FrontierAI #AIcommunity #AIbuilders #DevTools #GenerativeAI #Reels",
  "caption_yt": "Perplexity announced Nemotron 3 Ultra is now available for Pro and Max subscribers — Nvidia's new open model, built for long-running agents. The interesting move isn't the model. It's the distribution. The model is technically open. The access through Perplexity is gated behind paid tiers. That's the pattern worth tracking through 2026: open weights are the loss-leader, the paid subscription is the product. For anyone deciding whether to bet on open model ecosystems, the question is no longer 'are the weights free' but 'who controls the inference surface'. Source: https://x.com/perplexity_ai/status/2062976272436002825 #AI #AINews #LLM #ModelRelease #FrontierAI #AIcommunity #AIbuilders #DevTools #GenerativeAI #Shorts",
  "hashtags": [
    "#AI",
    "#AINews",
    "#LLM",
    "#ModelRelease",
    "#FrontierAI",
    "#AIcommunity",
    "#AIbuilders",
    "#DevTools",
    "#GenerativeAI",
    "#Shorts"
  ],
  "suggested_format": "single_screenshot",
  "b_roll_suggestions": [
    "Perplexity Pro tier UI screenshot",
    "Nvidia Nemotron model card",
    "Subscription paywall illustration"
  ],
  "music_mood": "serious",
  "screenshot_subject": "https://x.com/perplexity_ai/status/2062976272436002825",
  "platform_targets": ["instagram_reels", "youtube_shorts"],
  "inauthentic_content_risk": "low",
  "quality_gate_status": "passed",
  "quality_gate_reasons": [],
  "drafted_at": "2026-06-07T08:16:00+00:00",
  "model_used": "claude-sonnet-4-5-via-claude-code"
}
```

## Why this is a good draft

- **Refuses the press-release frame (Always #1):** The source is structured as a launch announcement ("Nemotron 3 Ultra is now available..."). A bad draft would lead with the launch. This script names the launch in sentence one and pivots immediately: "Notice what's actually happening here." The frame becomes the bundling tension, not the announcement.
- **Single stake (Always #2):** One opinion: *the subscription tier, not the model, is the new differentiation surface.* Carried verbatim through the commentary_line, the voiceover thesis, the body bullets, and the captions. The script does NOT also try to comment on agent capability, Nvidia's open-source posture, or Perplexity's product strategy generally — those are different scripts.
- **Builder-side question, not lab-side (positioning):** The take addresses the *buyer* (a builder evaluating which model ecosystem to bet on), not the *labs*. That's the channel's wedge — useful for builders, not just news for news's sake.
- **One number (Always #3):** "Nemotron 3 Ultra" is the only proper-noun number. No invented param counts, no inference prices, no benchmark scores. The source didn't give them; the script doesn't fabricate them.
- **CTA fits the item (CTA library):** "Source linked. Decide for yourself." is the right pick — the take is somewhat contrarian (treating an open-model launch as a paywall story), so the CTA hands authority back to the viewer rather than asserting more confidence.
- **No hype words (Never #1) and no clickbait hook (Never #6):** Hook is "An open model just went behind a paywall." — a sober, specific claim. Not "🚨 Perplexity just BROKE open source 🚨".
- **No fabricated facts (Never #3):** The source body is two short sentences. The script uses only what's in those sentences ("Pro and Max subscribers", "open model", "long-running agents", "Nvidia"). No invented dates, no invented model sizes, no invented benchmark superiority.
