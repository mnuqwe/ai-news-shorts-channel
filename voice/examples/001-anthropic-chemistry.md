# Example 001 — Anthropic Chemistry Post

Tier-1 lab post. Demonstrates: lead-with-implication, single staked opinion, "general models eating specialized scientific software" framing as the originality wedge.

## Input (ranked-item from Layer 2)

```json
{
  "id": "8b460878f8ae3a1ac7aa11efb8051d16",
  "source": "x",
  "source_handle": "@AnthropicAI",
  "url": "https://x.com/AnthropicAI/status/2062979607448682731",
  "title": "New Anthropic Science Blog: Making Claude a chemist. To manipulate a molecule, chemists first need to understand its structure. Their main tool is NMR spectroscopy. We found Opus 4.7 matches—and on some tasks beats—dedicated NMR software. Read more: https://www.anthropic.com/research/making-claude-a-chemist",
  "body": "New Anthropic Science Blog: Making Claude a chemist. To manipulate a molecule, chemists first need to understand its structure. Their main tool is NMR spectroscopy. We found Opus 4.7 matches—and on some tasks beats—dedicated NMR software. Read more: https://www.anthropic.com/research/making-claude-a-chemist",
  "posted_at": "2026-06-05T19:27:21+00:00",
  "tier": 1,
  "freshness_hours": 35.76,
  "prefilter_score": 5.01,
  "score": 8.5,
  "reason": "First major-lab post of the week tying a frontier model to a measurable scientific task; the NMR-software comparison is a clean, defensible visual.",
  "originality_angle": "Frame as 'general models eating specialized scientific software' — the moat shifts from algorithm to data.",
  "recommended_commentary_seed": "When a general LLM matches dedicated NMR tools, the moat for scientific-software vendors stops being the model and becomes the data pipeline.",
  "suggested_format": "single_screenshot",
  "inauthentic_content_risk": "low"
}
```

## Output (script.json)

```json
{
  "draft_id": "draft_2026-06-06_8b460878",
  "item_id": "8b460878f8ae3a1ac7aa11efb8051d16",
  "source_url": "https://x.com/AnthropicAI/status/2062979607448682731",
  "source_handle": "@AnthropicAI",
  "headline": "Claude does NMR",
  "commentary_line": "When a general model matches dedicated NMR software, the moat shifts from algorithm to who owns the chemistry data.",
  "voiceover_script": "Anthropic put Opus 4.7 on a chemist's job: reading NMR spectra to figure out a molecule's structure. They say it matches, and on some tasks beats, the dedicated NMR software chemists already use. The interesting part isn't that the model can do it. It's that a general-purpose LLM is now competitive with a specialized scientific tool that took years to build. If that pattern holds, the moat for science-software vendors stops being the model and becomes the data pipeline. Source linked — Anthropic's writeup is worth twenty minutes. If you ship with this, what would change in your stack?",
  "voiceover_duration_sec": 38,
  "body": [
    "Opus 4.7 reads NMR spectra",
    "Matches dedicated NMR software",
    "Beats it on some tasks",
    "Moat shifts from model to data",
    "Specialist tools now feel rentable"
  ],
  "hook": "Claude is now competitive with NMR software.",
  "cta": "If you ship with this, what would change in your stack?",
  "on_screen_text": [
    "Claude does NMR",
    "Source: @AnthropicAI",
    "Matches dedicated software",
    "Moat = data, not model"
  ],
  "caption_ig": "Anthropic put Opus 4.7 on a real chemist task — reading NMR spectra to identify molecular structure — and say it matches, sometimes beats, the dedicated software chemists already use. The headline isn't 'Claude is smart'. It's that a general-purpose LLM is now competitive with a specialized scientific tool that took years to build. If that pattern holds, the moat for science-software vendors stops being the model. It becomes whoever owns the chemistry data. Source linked. Worth the read. #AI #AINews #LLM #Anthropic #Claude #FrontierAI #AIresearch #DeepLearning #PaperOfTheDay #AIbuilders #Reels",
  "caption_yt": "Anthropic published a science blog showing Opus 4.7 reading NMR spectra to identify molecular structure — matching, and on some tasks beating, the dedicated NMR software chemists already use. The interesting part isn't that the model can do chemistry. It's that a general-purpose LLM is now competitive with a specialized scientific tool that took years to build. If that pattern holds across other vertical scientific software, the moat for those vendors stops being the model architecture. It becomes whoever owns the proprietary data and the lab pipeline that feeds it. Source: https://www.anthropic.com/research/making-claude-a-chemist #AI #AINews #LLM #Anthropic #Claude #FrontierAI #AIresearch #DeepLearning #PaperOfTheDay #AIbuilders #Shorts",
  "hashtags": [
    "#AI",
    "#AINews",
    "#LLM",
    "#Anthropic",
    "#Claude",
    "#FrontierAI",
    "#AIresearch",
    "#DeepLearning",
    "#PaperOfTheDay",
    "#AIbuilders",
    "#Reels"
  ],
  "suggested_format": "single_screenshot",
  "b_roll_suggestions": [
    "NMR spectrum chart with peaks",
    "Molecular structure 3D render",
    "Anthropic blog post hero image"
  ],
  "music_mood": "neutral",
  "screenshot_subject": "https://www.anthropic.com/research/making-claude-a-chemist",
  "platform_targets": ["instagram_reels", "youtube_shorts"],
  "inauthentic_content_risk": "low",
  "quality_gate_status": "passed",
  "quality_gate_reasons": [],
  "drafted_at": "2026-06-07T08:15:00+00:00",
  "model_used": "claude-sonnet-4-5-via-claude-code"
}
```

## Why this is a good draft

- **Lead-with-implication (Always #1):** The voiceover opens with what Anthropic *did*, then pivots in sentence three to what it *means* ("a general-purpose LLM is now competitive with a specialized scientific tool"). The implication is the engine, not the announcement.
- **One staked opinion (Always #2):** The whole script commits to one stake: *the moat for science-software vendors shifts from model to data*. That's a real opinion the source itself doesn't make — Anthropic's post is about capability; the channel's take is about market structure. This is the originality wedge, transplanted from the Layer 2 `originality_angle` and made concrete.
- **One number (Always #3):** Only "Opus 4.7" appears in the voiceover. No invented benchmark percentages, no parameter counts, no token prices. Discipline.
- **Source credit visible (Always #4):** "Source: @AnthropicAI" is a dedicated `on_screen_text` overlay, the source URL is in `caption_yt`, and the voiceover says "Anthropic" by name in sentence one and "Anthropic's writeup" in the closing.
- **No hype words (Never #1):** Banned-word scan passes — no "huge", "wild", "massive", "revolutionary", "breakthrough". The strongest descriptor is "interesting" and even that's qualified.
- **No invented facts (Never #3):** The script says "matches, and on some tasks beats" — exact phrasing from the source. It does NOT invent a benchmark percentage or claim chemistry-task superiority that isn't stated.
- **Forward-motion close (Always #7):** Ends with the builder-question CTA, not "this is exciting".
