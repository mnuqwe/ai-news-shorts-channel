# Example 003 — r/LocalLLaMA KVarN KV-cache benchmark

Tier-3 community source. Demonstrates: how to handle community-source items differently from official-lab items — credit the author, frame claims as claims, name the open question, never give the result lab-level authority.

This is the trickiest of the three voice patterns. Community items are often the *most* useful technically (a builder testing on real hardware tells you more than a press release) but they're also the *least* validated. Voice rule 6 ("Differentiate community claims from lab claims") is the spine of this draft.

## Input (ranked-item from Layer 2)

```json
{
  "id": "3aed2c980fa475fb20116933bd02cc70",
  "source": "reddit",
  "source_handle": "r/LocalLLaMA",
  "url": "https://www.reddit.com/r/LocalLLaMA/comments/1tyockn/kv_cache_quant_benchmarks_kvarn_6bit_matches_q8_0/",
  "title": "KV cache quant benchmarks: KVarN 6-bit matches q8_0, 4-bit matches q5_0. Massive!",
  "body": "TL;DR Based on long context KLD benchmarks, KVarN appears to be just better than usual llama.cpp KV cache quants. At every size, KVarN matches precision of usual quants of one bit higher. Tested in BeeLlama v0.3.2 Preview (fork of llama.cpp with DFlash). Benchmarked on Qwen 3.6 27B Q5_K_S + 64k context. Author: /u/Anbeeld. Caveat from the post: prompt processing is slower for now, implementation is raw and likely optimizable.",
  "posted_at": "2026-06-06T18:06:48+00:00",
  "tier": 3,
  "freshness_hours": 13.1,
  "prefilter_score": 4.954,
  "score": 7.0,
  "reason": "Concrete community benchmark on long-context KV-cache quantization with a specific testable claim; high reproducibility hook for local-LLM builders.",
  "originality_angle": "Frame as 'if this replicates outside the author's fork, KV-cache quant defaults change for everyone with under 16GB VRAM' — testable hypothesis, not endorsed result.",
  "recommended_commentary_seed": "If KVarN holds up in independent runs, 6-bit becomes the new q8_0 floor for long-context local inference. Big if.",
  "suggested_format": "chart_callout",
  "inauthentic_content_risk": "low"
}
```

## Output (script.json)

```json
{
  "draft_id": "draft_2026-06-06_3aed2c98",
  "item_id": "3aed2c980fa475fb20116933bd02cc70",
  "source_url": "https://www.reddit.com/r/LocalLLaMA/comments/1tyockn/kv_cache_quant_benchmarks_kvarn_6bit_matches_q8_0/",
  "source_handle": "r/LocalLLaMA",
  "headline": "KV cache, one bit lower",
  "commentary_line": "If KVarN replicates outside the author's own fork, 6-bit becomes the new q8_0 floor for long-context local inference.",
  "voiceover_script": "A user on r/LocalLLaMA, /u/Anbeeld, posted long-context benchmarks claiming a new KV-cache quant called KVarN matches the precision of standard quants one bit higher. Six-bit roughly matches q8_0. Four-bit roughly matches q5_0. Tested on Qwen 3.6 in their own fork of llama dot cpp. Two things matter here. One, this is a single-author benchmark, not a paper, not validated yet. Two, if it replicates in independent runs, the defaults for long-context local inference shift one tier down. That's real VRAM saved for anyone running on 12 or 16 gigabyte cards. The author also flags prompt processing is slower for now. Saving this for when someone says local long-context is solved.",
  "voiceover_duration_sec": 47,
  "body": [
    "Community KV-cache benchmark",
    "6-bit claims to match q8_0",
    "Single-author fork, not validated",
    "Prompt processing slower for now",
    "Big if it replicates"
  ],
  "hook": "A community KV-cache claim worth testing.",
  "cta": "Saving this for when someone says local long-context is solved.",
  "on_screen_text": [
    "KV cache, one bit lower",
    "Source: r/LocalLLaMA",
    "/u/Anbeeld claims",
    "Not validated yet"
  ],
  "caption_ig": "A user on r/LocalLLaMA (/u/Anbeeld) posted long-context KV-cache benchmarks claiming a new quant called KVarN matches the precision of standard quants one bit higher. 6-bit roughly matches q8_0. 4-bit roughly matches q5_0. Tested on Qwen 3.6 in their own fork of llama.cpp. Two things matter. One — single-author benchmark, not validated. Two — if it replicates, the default for long-context local inference shifts one tier down. Real VRAM saved for 12-16GB cards. Caveat from the author: prompt processing slower for now. Source linked. #AI #AINews #LLM #LocalLLM #LLMbenchmark #DeepLearning #AIresearch #OpenSource #AIcommunity #AIbuilders #Reels",
  "caption_yt": "A user on r/LocalLLaMA (username /u/Anbeeld) posted long-context KV-cache benchmarks claiming a new quantization scheme called KVarN matches the precision of standard llama.cpp KV-cache quants one bit higher. 6-bit roughly matches q8_0. 4-bit roughly matches q5_0. Benchmark was run on Qwen 3.6 27B Q5_K_S at 64k context, in the author's own fork of llama.cpp called BeeLlama v0.3.2 Preview. Two things matter for builders. First, this is a single-author benchmark in the author's own fork — not a paper, not validated externally. Second, if it replicates in independent runs, the default for long-context local inference shifts one tier down. That's real VRAM saved for anyone running on 12 or 16 GB cards. The author also flags that prompt processing is slower for now. Worth tracking. Worth testing. Source: https://www.reddit.com/r/LocalLLaMA/comments/1tyockn/ #AI #AINews #LLM #LocalLLM #LLMbenchmark #DeepLearning #AIresearch #OpenSource #AIcommunity #AIbuilders #Shorts",
  "hashtags": [
    "#AI",
    "#AINews",
    "#LLM",
    "#LocalLLM",
    "#LLMbenchmark",
    "#DeepLearning",
    "#AIresearch",
    "#OpenSource",
    "#AIcommunity",
    "#AIbuilders",
    "#Shorts"
  ],
  "suggested_format": "chart_callout",
  "b_roll_suggestions": [
    "KV-cache quant comparison table",
    "VRAM usage bar chart",
    "llama.cpp terminal output"
  ],
  "music_mood": "neutral",
  "screenshot_subject": "https://www.reddit.com/r/LocalLLaMA/comments/1tyockn/kv_cache_quant_benchmarks_kvarn_6bit_matches_q8_0/",
  "platform_targets": ["instagram_reels", "youtube_shorts"],
  "inauthentic_content_risk": "low",
  "quality_gate_status": "passed",
  "quality_gate_reasons": [],
  "drafted_at": "2026-06-07T08:17:00+00:00",
  "model_used": "claude-sonnet-4-5-via-claude-code"
}
```

## Why this is a good draft

- **Community-vs-lab attribution (Always #6 — the rule this example exists to demonstrate):** The voiceover names the source as "a user on r/LocalLLaMA, /u/Anbeeld" — a person, not an institution. The verbs are *claims* and *posted*, not *announces* or *finds*. The on_screen_text says "/u/Anbeeld claims" and "Not validated yet" as a literal overlay. The Reddit OP framing ("Massive!") is stripped — the channel doesn't inherit the author's enthusiasm. Compare to Example 001 where "Anthropic put Opus 4.7 on..." is stated as fact: the asymmetry is intentional.
- **Single stake (Always #2):** One take: *if this replicates, defaults shift one tier down for low-VRAM local inference.* The "if" is load-bearing — it's the whole stake. The script does NOT also editorialize on quant research broadly, on llama.cpp's roadmap, or on whether community benchmarks are reliable in general.
- **Names the open question (Always #7):** Forward motion here isn't a builder-question CTA — it's the open question the source itself didn't answer ("does this replicate outside the author's fork?"). The CTA "Saving this for when someone says local long-context is solved" lands the dry-taste close.
- **One number (Always #3):** "Six-bit" / "four-bit" / "q8_0" / "q5_0" / "Qwen 3.6" — these aren't really separate "numbers" in the rule's sense; they're the comparison the source is built around and have to appear together to be intelligible. The rule's intent (no number-soup) is honored: the script doesn't also throw in tok/s figures, the 64k context length in the voiceover, or BeeLlama version strings. Those go in caption_yt where readers can dig in.
- **Caveat surfaced (originality):** The voiceover explicitly carries the author's own caveat — "prompt processing is slower for now". A bad draft would hide this to make the take cleaner. The voice rule on attribution requires representing the source faithfully, including its limitations.
- **No fabricated facts (Never #3):** Every technical claim ("6-bit matches q8_0", "4-bit matches q5_0", "Qwen 3.6", "fork of llama.cpp", "/u/Anbeeld", "BeeLlama v0.3.2", "prompt processing slower") is in the source body. The script does NOT invent a tok/s improvement number, a memory-savings percentage, or a comparison to other quant schemes the source didn't mention.
- **Voiceover length (length_pass):** ~138 words. Sits in the YT range (90–160) and just over the universal default (60–120). This item warranted the longer end because the community-attribution disclaimer takes real words to do correctly — a 60-word version would either drop the caveat or mis-frame the claim as validated. Voice serves accuracy first.
