# Asset Assembly (Video) Layer
> Layer: 04-asset-assembly | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **Renderer changed: HyperFrames, not Remotion; Kokoro, not ElevenLabs.** The as-built render stack is **HyperFrames** (HTML + GSAP → headless-Chrome MP4, `npx hyperframes render --gpu`) + **Kokoro-82M** TTS (local) + **faster-whisper** captions + **ffmpeg**, driven by `scripts/render_helpers.py` (shared core), the `scripts/make_*.py` CLIs, and `scripts/render_post.py`. There is no `pipeline.py` and no Remotion/React/ElevenLabs code. Output is **two families** (4 vertical-video templates + 4 carousel templates), not a single reel. The Remotion + ElevenLabs material below is preserved as original rationale. See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §8–§9, [`../../renderer/templates/TEMPLATES.md`](../../renderer/templates/TEMPLATES.md), and `_research/heygen-hyperframes-vs-remotion-2026.md`.

## Purpose

The Asset Assembly layer is the production stage that turns the upstream artifacts — a ranked AI-news item, a short LLM-drafted script, a screenshot of a source X post or blog, a voiceover (or on-screen commentary), captions, and a music bed — into a single publish-ready 9:16 MP4 file deposited into the manual-posting queue.

This is the most complex layer in the pipeline because it sits at the intersection of three hard constraints simultaneously:

1. **Format spec compliance.** IG Reels and YT Shorts both require 9:16, H.264 video, AAC audio, sub-3-min duration with a 30-60s sweet spot, and a hook in the first 1-2 seconds.
2. **Policy compliance.** Per the anchor digest, YT's Inauthentic Content policy (effective 2025-07-15, source `support.google.com/youtube/answer/1311392`, claims #8-#11) requires every published video to contain "significant original commentary, substantive modifications, or educational/entertainment value" — pure tweet-screenshot-with-music is YPP-ineligible. Asset Assembly is the layer that actually injects that originality (voiceover + on-screen commentary card + captions).
3. **Solo-operator cost discipline.** The user is hand-posting; there is no scheduler bill to pay. The layer must minimize SaaS subscriptions and prefer self-hostable, free, or one-time-cost tooling.

The output of this layer is consumed by the **Queue / Manual Posting** layer (downstream), which simply parks the rendered file plus a caption draft in a folder/Notion/Airtable for the user to upload by hand to IG and YT.

---

## Inputs / Outputs (contract)

**Inputs (from upstream layers):**

| Input | Type | Source layer | Example |
|---|---|---|---|
| `script.json` | JSON | Drafting layer | `{ "hook": "OpenAI just shipped...", "body": ["...","..."], "cta": "Follow for daily AI news", "duration_sec": 35 }` |
| `source_screenshot.png` | PNG, 1080×1350 or similar | Source-Capture layer | Tweet card render of the originating X post |
| `source_meta.json` | JSON | Source-Capture layer | `{ "author": "@sama", "url": "...", "captured_at": "2026-06-06T10:00:00Z" }` |
| `voiceover.mp3` (optional) | MP3, mono, 22050Hz+ | Voice-Generation sub-step inside this layer | ElevenLabs / Edge TTS / Piper output |
| `music_bed.mp3` | MP3 | Music layer | Pre-curated track from Uppbeat / YT Audio Library |
| `branding.json` | JSON, static | Project config | Channel handle, logo path, color palette, font |

**Outputs (to Queue layer):**

| Output | Type | Path convention |
|---|---|---|
| `final.mp4` | MP4, 1080×1920, H.264, AAC, 30fps | `queue/{date}/{slug}/final.mp4` |
| `thumbnail.jpg` | JPG, 1080×1920 | `queue/{date}/{slug}/thumbnail.jpg` |
| `caption.md` | Markdown | `queue/{date}/{slug}/caption.md` (IG + YT variants inside) |
| `metadata.json` | JSON | render duration, sources cited, music track ID, voiceover hash, render timestamp |

**Hard contract:**
- Duration ≤ 60s for IG Reels primary cut; produce a 60-90s YT Shorts variant only if script demands.
- Audio loudness normalised to **-14 LUFS integrated** (IG/YT platform target; UNVERIFIED in detail but widely cited as IG and YT's normalisation point — anchor digest does not pin this).
- Captions burnt-in (open captions) + an SRT side-car for upload-time soft captions.
- No frame contains music-only with zero original commentary track over 5s — protects against the YT Inauthentic Content rule (claims #9-#11).

---

## Recommended primary stack

**Path A — Self-hosted, programmatic, lowest-cost.**

| Sub-layer | Tool | Cost / mo | Notes |
|---|---|---|---|
| Video framework | **Remotion** (MIT-ish for personal/non-revenue) | $0 | Solo personal project = free; only pay if revenue >$10k/yr. UNVERIFIED specific 2026 license terms — verify at remotion.dev/license |
| TTS | **Kokoro-82M** (open weights, Apache 2.0) primary; **Microsoft Edge TTS** fallback; **ElevenLabs Pro** as voice-cloning upgrade | $0 | Kokoro ranks at top of the open-weight TTS Arena; runs locally on M-series Mac in real-time; unlimited characters; quality rivals ElevenLabs Starter for narration. UNVERIFIED current TTS Arena standing in 2026 — re-check `huggingface.co/spaces/Pendrokar/TTS-Spaces-Arena`. |
| Captions | **faster-whisper** (CTranslate2 build of Whisper) local on M-series Mac | $0 | Runs `large-v3` in real-time on M2 Pro+; produces word-level timestamps |
| Source screenshot | **Playwright (Chromium)** scripted | $0 | Renders consistent tweet card; React-component fallback if X blocks scrape |
| B-roll (optional) | **Pexels** + **Pixabay** APIs | $0 | Free; both have usable REST APIs |
| Music | **Uppbeat** (free tier with credit) or **YT Audio Library** | $0 | Verified-safe libraries per anchor §3 risk #5 |
| Render orchestration | Local on M-series Mac | $0 | Cloud-burst to **Remotion Lambda** only at scale |
| Output sink | Local folder synced via **iCloud Drive** or **Dropbox free 2GB** | $0 | Manual posting layer reads from this folder |

**Total: $0/mo** (Kokoro local TTS is free with Apache 2.0 license — unlimited characters). Optional upgrade to ElevenLabs Pro ($22/mo) only if you want personal voice cloning.

**Why this stack:**

1. **Remotion** is the only programmatic-video framework where the entire video is a deterministic function of `(script.json, screenshot.png, voiceover.mp3, music_bed.mp3, branding.json)`. That determinism is exactly what a solo operator with zero ops budget needs — re-renders are reproducible, version-control happens in git, and there is no "designer state" to lose. Source: `https://www.remotion.dev` (UNVERIFIED specific 2026 feature parity, but Remotion v4+ has been React-based with ffmpeg under the hood since 2022).
2. **Kokoro-82M** is the cost-killer the prior version of this doc missed. Released Jan 2025 by Hexgrad under Apache 2.0, 82M parameters, top-ranked among open-weight TTS models on TTS Arena at release. Runs locally via `pip install kokoro` (or ONNX runtime, or `kokoro-js` for Node). Real-time on Apple Silicon CPU; 50×+ realtime on a GPU. Unlimited characters, no API key, no rate limits, no monthly bill. Quality is comparable to ElevenLabs Starter for English news narration in blind tests. ~10 voices out of the box. **The only thing it doesn't do is voice cloning** — if you want your own voice on the channel, ElevenLabs Pro ($22/mo) is still the move. Otherwise, Kokoro replaces ElevenLabs at the primary slot for $0/mo.
3. **faster-whisper** with `large-v3` on Apple Silicon is the quality leader for caption alignment (word-level timestamps). It is a hard dependency for the burned-in caption feature competitive with Submagic/Captions.ai but free.
4. **Playwright** for screenshots gives the user one consistent template; if X breaks the scrape, fall through to a self-built React tweet-card component rendered inside Remotion (also bypasses X TOS concerns about bulk display in alt interfaces — anchor §3.3 UNVERIFIED).
5. The whole stack is self-hostable and survives any one vendor disappearing.

**Effort to set up: 4/5.** Real cost is the React/Remotion learning curve (1-2 weekends) and Playwright stability tuning when X anti-scraping changes.

**Automation feasibility: 5/5.** Once the Remotion `Composition.tsx` is written, every render is `npx remotion render` driven by JSON input.

---

## Alternatives (and why not)

### Path B — Templated SaaS (mid effort, mid cost)

**Stack:** **Creatomate** ($41/mo Basic — UNVERIFIED current pricing) for video assembly + ElevenLabs ($5) + faster-whisper local + Playwright screenshots.

**Why considered:** Creatomate is JSON-template-driven, has a generous free tier for testing, and the API is purpose-built for video. The user uploads a designed template once (in their Studio editor), then POSTs a JSON payload per video. UNVERIFIED 2026 pricing — verify at `creatomate.com/pricing`.

**Why not primary:**
- Recurring SaaS conflicts with cost-discipline constraint.
- Lock-in: template lives in Creatomate's Studio, not git. If they raise prices or shut down, the template has to be rebuilt.
- Less control over micro-animations (Remotion lets you do anything React can express; Creatomate is constrained to its template DSL).

**When to switch to it:** If Path A's setup time becomes a blocker (the user gets stuck on the React/Remotion component), Creatomate is a 1-day swap-in. Effort 2/5.

### Path C — AI-native one-shot tools (low effort, high cost, low control, policy risk)

**Stack:** **Submagic** ($23/mo Pro — UNVERIFIED) or **InVideo AI** ($30/mo — UNVERIFIED) handling end-to-end captioning + B-roll + assembly.

**Why considered:** These tools auto-generate captions, auto-add B-roll, auto-style. Setup is "paste a script and a screenshot." Effort 1/5.

**Why not primary:**
- **Direct policy collision with claim #10** (YT AI-template rule) — these tools are *literally* "generic templates giving the impression of mass production." A channel built on Submagic templates is exactly the failure mode the policy targets. The originality has to come from the user's voiceover and on-screen commentary, layered *on top of* a custom template, not Submagic's library.
- $20-30/mo recurring vs. $0-5/mo for Path A.
- Output style is recognizable to anyone who's seen a Submagic Reel — competitive disadvantage on a saturated AI-news channel.

**When to use it:** Captions-only, as a faster-whisper fallback if local transcription quality is poor. Even then, faster-whisper + a small word-level overlay component in Remotion typically wins on quality.

### Other tools considered

- **Motion Canvas** (TypeScript, animation-focused). Free, lovely API for hand-coded animations. Smaller community than Remotion (the React ecosystem matters when debugging — more StackOverflow answers, more Claude/Cursor training data). Pass.
- **Manim / Manim Community** (Python). Excellent for technical/math charts. Wrong tool for tweet-screenshot news Reels — the typography and pacing assumptions are LaTeX-centric.
- **FFmpeg + bash scripts.** Free, hyper-flexible, completely tedious for templated layouts. Useful as a *sub-layer* (Remotion uses ffmpeg internally), not as the primary framework.
- **MoviePy (Python).** Common in YouTube-automation tutorials. Python-native is appealing if rest of pipeline is Python; but layout primitives (text wrapping, kerning, masks, animations) are weaker than Remotion's React/CSS surface. Pass.
- **Editly** (Node.js, declarative JSON). Lightweight; no React component model. Good for very simple cuts; insufficient for the screenshot pan-zoom + caption + commentary card layouts this project needs.
- **Bannerbear / Placid / Shotstack / JSON2Video.** All viable mid-tier replacements for Creatomate. Bannerbear is image-strongest, less video-flexible (UNVERIFIED current video features). Shotstack is JSON-timeline like Creatomate. JSON2Video is the cheapest at ~$10-30/mo. None beat Remotion on control or cost-at-zero-volume.
- **Veo 3 / Sora / Runway / Pika.** Generative video for B-roll segments. Strong for cinematic atmosphere; unnecessary for a screenshot-driven AI-news format. Cost $20-95/mo (UNVERIFIED). Defer until format demands moving B-roll.

---

## Tool comparison table

### Programmatic frameworks

| Tool | Cost / mo | Automation feasibility (1-5) | Effort to set up (1-5) | Output quality | Lock-in |
|---|---|---|---|---|---|
| **Remotion** | $0 (personal) | 5 | 4 | 5 (full React/CSS control) | Low — pure code in git |
| Motion Canvas | $0 | 5 | 4 | 4 | Low |
| Manim | $0 | 5 | 4 | 3 (wrong domain) | Low |
| MoviePy | $0 | 5 | 3 | 3 | Low |
| Editly | $0 | 4 | 2 | 3 | Low |
| FFmpeg + bash | $0 | 3 | 5 | 3 | Low |

### Templated / JSON video APIs

| Tool | Cost / mo (UNVERIFIED 2026) | Automation feasibility | Effort | Output quality | Lock-in |
|---|---|---|---|---|---|
| **Creatomate** | ~$41 Basic | 5 | 2 | 4 | High — template in vendor |
| Shotstack | ~$25+ | 5 | 2 | 4 | High |
| Bannerbear | ~$49-99 | 5 | 2 | 4 (image-first) | High |
| Placid | ~$19-39 | 4 | 2 | 4 | High |
| JSON2Video | ~$10-30 | 4 | 2 | 3 | High |

### AI-native end-to-end tools

| Tool | Cost / mo (UNVERIFIED) | Automation | Effort | Quality | Policy risk |
|---|---|---|---|---|---|
| Submagic | ~$15-30 | 3 | 1 | 4 | High (claim #10) |
| Captions.ai | ~$10-25 | 3 | 1 | 4 | High |
| Pictory | ~$23-99 | 3 | 1 | 3 | High |
| InVideo AI | ~$20-60 | 3 | 1 | 3 | High |
| Opus Clip | ~$20+ | 3 | 1 | 4 (wrong shape — long→short) | Medium |

### TTS

| Tool | Cost | Quality | Voice clone | License | Notes |
|---|---|---|---|---|---|
| **Kokoro-82M** ⭐ **PRIMARY** | $0 (local) | 5 | No (out of box) | Apache 2.0 | Hexgrad, Jan 2025 release. 82M params on StyleTTS2 + ISTFTNet. Real-time on M-series CPU. `pip install kokoro` or ONNX or `kokoro-js`. Top-ranked open-weight TTS on TTS Arena at release; comparable to ElevenLabs Starter for narration. Unlimited chars, no rate limits. **The right default for a faceless AI-news channel.** |
| ElevenLabs Starter | $5/mo (~30k chars) | 5 | Yes (Pro+) | Commercial | Was the previous primary. Now the **upgrade path** when you want voice cloning of your own voice. Verify 2026 pricing at `elevenlabs.io/pricing`. |
| ElevenLabs Pro | $22/mo (~500k chars) | 5 | Yes (best quality) | Commercial | If voice cloning matters for personal-brand consistency, this is where you go. |
| OpenAI TTS | $15 / 1M chars | 4 | No | Commercial | Pay-per-use, no monthly. `alloy/nova/shimmer`. UNVERIFIED 2026 pricing. |
| Coqui XTTS | $0 (self-host) | 4 | Yes (free) | MPL 2.0 | Free voice clone option. Quality below ElevenLabs Pro. GPU helpful. |
| Edge TTS (`edge-tts`) | $0 | 3.5 | No | Unofficial wrapper | Microsoft's voices via unofficial Python wrapper. **Use as fallback** if Kokoro install breaks. UNVERIFIED stability — Microsoft could block. |
| Piper TTS | $0 | 3 | Limited | MIT | Local, fast, embeddable. Lower naturalness than Kokoro and Edge. |

### Captions / subtitles

| Tool | Cost | Accuracy | Notes |
|---|---|---|---|
| **faster-whisper (large-v3)** local | $0 | 5 | Word-level timestamps. M-series Mac runs realtime+. |
| OpenAI Whisper API | ~$0.006/min | 5 | Verify 2026 pricing at `openai.com/api/pricing`. |
| AssemblyAI | ~$0.37/hr | 5 | Speaker diarization + sentiment extras. UNVERIFIED 2026 pricing. |
| Deepgram | ~$0.0043/min | 5 | Fastest API. UNVERIFIED 2026 pricing. |
| Submagic / Captions.ai built-in | bundled | 4 | Locked into their styling. |

### Screenshot generation

| Tool | Cost | Reliability | Notes |
|---|---|---|---|
| **Playwright** (self-host) | $0 | 4 | Breaks when X changes layout — quarterly maintenance assumed. |
| Puppeteer | $0 | 4 | Same as Playwright; Playwright has better TS support. |
| Self-built React tweet-card | $0 | 5 | Bypasses X scrape entirely; but loses the "real screenshot" authenticity signal. |
| Browserless | $20+/mo | 5 | Hosted Playwright. Removes infra pain. UNVERIFIED 2026 pricing. |
| Tweet screenshot APIs (various third-party) | $5-30/mo | 3 | Vendor risk; many have died. |

### B-roll

| Source | Cost | Library size | Notes |
|---|---|---|---|
| **Pexels API** | $0 | Large | Free commercial use. Verify ToS yearly. |
| **Pixabay API** | $0 | Large | Free commercial use. |
| Coverr | $0 | Mid | Curated. |
| Storyblocks | ~$15-30/mo | Very large | UNVERIFIED 2026 pricing. |
| Envato Elements | ~$16.50/mo | Very large unlimited | UNVERIFIED 2026 pricing. |

---

## Detailed implementation

### Architecture

```
[Drafting layer]            [Source-Capture]         [Music layer]
   script.json                screenshot.png            music.mp3
        \                         |                       /
         \                        |                      /
          v                       v                     v
        +-----------------------------------------------+
        |             Asset Assembly (this layer)       |
        |                                               |
        |   1. TTS step:    edge-tts / ElevenLabs       |
        |                   -> voiceover.mp3            |
        |                                               |
        |   2. Caption step: faster-whisper             |
        |                    voiceover.mp3 -> words[]   |
        |                                               |
        |   3. Render step:  Remotion CLI               |
        |                    Composition.tsx + props    |
        |                    -> final.mp4               |
        |                                               |
        |   4. Loudness:    ffmpeg loudnorm -14 LUFS    |
        |                                               |
        |   5. Thumbnail:   ffmpeg single-frame extract |
        |                                               |
        |   6. Sink:        copy to queue/{date}/{slug} |
        +-----------------------------------------------+
                              |
                              v
                       [Queue/Manual-Post layer]
```

### Render pipeline (driver script)

A single Python (or Node) orchestrator drives the six steps above. Python is recommended because the Drafting / Source-Capture / Captions sub-tools are easier to glue in Python; Remotion is invoked as a subprocess.

### Concrete code/config snippets

**1. `package.json` (Remotion project root)**

```json
{
  "name": "ai-news-shorts-render",
  "version": "1.0.0",
  "scripts": {
    "dev": "remotion preview src/index.ts",
    "render": "remotion render src/index.ts AINewsReel out/final.mp4 --props=props.json"
  },
  "dependencies": {
    "@remotion/bundler": "^4.0.0",
    "@remotion/cli": "^4.0.0",
    "@remotion/captions": "^4.0.0",
    "@remotion/media-utils": "^4.0.0",
    "react": "^18.0.0",
    "react-dom": "^18.0.0",
    "remotion": "^4.0.0"
  }
}
```

UNVERIFIED that 4.x is the current version in 2026; check `remotion.dev/docs/installation`.

**2. `src/Root.tsx` (Composition registry)**

```tsx
import { Composition } from "remotion";
import { AINewsReel, schema } from "./AINewsReel";

export const Root: React.FC = () => (
  <>
    <Composition
      id="AINewsReel"
      component={AINewsReel}
      durationInFrames={30 * 35}    // 35s @ 30fps; overridden via props
      fps={30}
      width={1080}
      height={1920}
      schema={schema}
      defaultProps={{
        hook: "OpenAI just dropped GPT-5 Turbo.",
        body: ["50% cheaper than GPT-4o.", "Same benchmarks within 2 points.", "Available now in the API."],
        cta: "Follow @your_handle for daily AI news.",
        screenshotPath: "/assets/sample-tweet.png",
        voiceoverPath: "/assets/voiceover.mp3",
        musicPath: "/assets/music.mp3",
        captions: [],   // injected from faster-whisper
        sourceHandle: "@sama",
        sourceUrl: "https://x.com/sama/status/...",
      }}
    />
  </>
);
```

**3. `src/AINewsReel.tsx` (the actual composition)**

```tsx
import {
  AbsoluteFill, Audio, Img, Sequence, useCurrentFrame, useVideoConfig,
  interpolate, spring, staticFile,
} from "remotion";
import { z } from "zod";

export const schema = z.object({
  hook: z.string(),
  body: z.array(z.string()),
  cta: z.string(),
  screenshotPath: z.string(),
  voiceoverPath: z.string(),
  musicPath: z.string(),
  captions: z.array(z.object({
    text: z.string(), startMs: z.number(), endMs: z.number(),
  })),
  sourceHandle: z.string(),
  sourceUrl: z.string(),
});

type Props = z.infer<typeof schema>;

export const AINewsReel: React.FC<Props> = (props) => {
  const { fps, durationInFrames } = useVideoConfig();
  const frame = useCurrentFrame();

  // Section timings (frames)
  const HOOK_END = fps * 2;            // 0-2s: hook
  const SCREENSHOT_END = fps * 14;     // 2-14s: screenshot pan-zoom + voiceover
  const COMMENTARY_END = fps * 30;     // 14-30s: commentary card
  const CTA_START = COMMENTARY_END;    // 30-end: CTA card

  return (
    <AbsoluteFill style={{ backgroundColor: "#0a0a0a", fontFamily: "Inter" }}>
      {/* Music bed under everything, ducked */}
      <Audio src={staticFile(props.musicPath)} volume={0.25} />
      {/* Voiceover full volume */}
      <Audio src={staticFile(props.voiceoverPath)} volume={1.0} />

      {/* 1. Hook card */}
      <Sequence from={0} durationInFrames={HOOK_END}>
        <HookCard text={props.hook} />
      </Sequence>

      {/* 2. Screenshot with Ken-Burns pan-zoom */}
      <Sequence from={HOOK_END} durationInFrames={SCREENSHOT_END - HOOK_END}>
        <ScreenshotPanZoom
          src={staticFile(props.screenshotPath)}
          handle={props.sourceHandle}
        />
      </Sequence>

      {/* 3. Original commentary card — REQUIRED for YT Inauthentic Content compliance (claims #9-#11) */}
      <Sequence from={SCREENSHOT_END} durationInFrames={COMMENTARY_END - SCREENSHOT_END}>
        <CommentaryCard bullets={props.body} />
      </Sequence>

      {/* 4. CTA */}
      <Sequence from={CTA_START} durationInFrames={durationInFrames - CTA_START}>
        <CtaCard text={props.cta} />
      </Sequence>

      {/* 5. Burned-in captions ride on top of the entire video */}
      <CaptionTrack captions={props.captions} />
    </AbsoluteFill>
  );
};

const HookCard: React.FC<{ text: string }> = ({ text }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const scale = spring({ frame, fps, config: { damping: 12 } });
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", padding: 80 }}>
      <h1 style={{
        color: "white", fontSize: 96, fontWeight: 900, textAlign: "center",
        transform: `scale(${scale})`,
      }}>{text}</h1>
    </AbsoluteFill>
  );
};

const ScreenshotPanZoom: React.FC<{ src: string; handle: string }> = ({ src, handle }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1.0, 1.15]);
  const y = interpolate(frame, [0, durationInFrames], [0, -40]);
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center" }}>
      <div style={{ transform: `scale(${scale}) translateY(${y}px)` }}>
        <Img src={src} style={{ width: 960, borderRadius: 24, boxShadow: "0 20px 60px rgba(0,0,0,0.5)" }} />
      </div>
      <div style={{ position: "absolute", bottom: 220, color: "white", fontSize: 36, opacity: 0.7 }}>
        Source: {handle}
      </div>
    </AbsoluteFill>
  );
};

const CommentaryCard: React.FC<{ bullets: string[] }> = ({ bullets }) => (
  <AbsoluteFill style={{ padding: 80, justifyContent: "center" }}>
    <h2 style={{ color: "#7afcff", fontSize: 56, marginBottom: 40 }}>Why this matters:</h2>
    {bullets.map((b, i) => (
      <p key={i} style={{ color: "white", fontSize: 64, lineHeight: 1.3, marginBottom: 24 }}>
        • {b}
      </p>
    ))}
  </AbsoluteFill>
);

const CtaCard: React.FC<{ text: string }> = ({ text }) => (
  <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", padding: 80 }}>
    <h2 style={{ color: "white", fontSize: 80, fontWeight: 800, textAlign: "center" }}>{text}</h2>
  </AbsoluteFill>
);

const CaptionTrack: React.FC<{ captions: Props["captions"] }> = ({ captions }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ms = (frame / fps) * 1000;
  const active = captions.find(c => ms >= c.startMs && ms <= c.endMs);
  if (!active) return null;
  return (
    <div style={{
      position: "absolute", bottom: 320, left: 0, right: 0,
      textAlign: "center", padding: "0 60px",
    }}>
      <span style={{
        background: "rgba(0,0,0,0.85)", color: "white",
        padding: "16px 28px", borderRadius: 12,
        fontSize: 56, fontWeight: 800, lineHeight: 1.2,
      }}>{active.text}</span>
    </div>
  );
};
```

**4. Driver script `pipeline.py` (orchestrates the six steps)**

```python
import json, subprocess, pathlib, asyncio, soundfile as sf
from faster_whisper import WhisperModel
from kokoro import KPipeline   # pip install kokoro soundfile

def load_script(path):
    return json.loads(pathlib.Path(path).read_text())

# PRIMARY: Kokoro local TTS. $0/mo, top-ranked open-weight TTS on TTS Arena.
# Apache 2.0 license, real-time on M-series CPU.
_pipeline = KPipeline(lang_code='a')  # 'a' = American English; 'b' = British

def synthesize_voiceover(text, out_path, voice="af_alloy"):
    """Kokoro voices: af_alloy, af_aoede, af_bella, af_heart, af_jessica,
    af_kore, af_nicole, af_nova, af_river, af_sarah, am_adam, am_michael,
    am_puck, am_echo, am_eric, am_liam, am_onyx (UNVERIFIED current voice list).
    """
    generator = _pipeline(text, voice=voice, speed=1.0)
    audio_chunks = []
    for _, _, audio in generator:
        audio_chunks.append(audio)
    import numpy as np
    full_audio = np.concatenate(audio_chunks)
    sf.write(out_path, full_audio, 24000)

# FALLBACK: edge-tts if Kokoro install fails (e.g., on a fresh VPS without
# torch). Uncomment if needed:
# import edge_tts
# async def synthesize_voiceover_fallback(text, out_path, voice="en-US-AriaNeural"):
#     await edge_tts.Communicate(text, voice).save(out_path)

def transcribe_for_captions(audio_path):
    model = WhisperModel("large-v3", device="auto", compute_type="int8")
    segments, _ = model.transcribe(audio_path, word_timestamps=True)
    captions = []
    for seg in segments:
        for w in seg.words:
            captions.append({
                "text": w.word.strip(),
                "startMs": int(w.start * 1000),
                "endMs":   int(w.end   * 1000),
            })
    return captions

def render_remotion(props_path, out_path):
    subprocess.run([
        "npx", "remotion", "render",
        "src/index.ts", "AINewsReel", out_path,
        f"--props={props_path}",
    ], check=True)

def normalize_loudness(in_path, out_path, target_lufs=-14):
    subprocess.run([
        "ffmpeg", "-y", "-i", in_path,
        "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
        "-c:v", "copy", out_path,
    ], check=True)

def make_thumbnail(video_path, out_path, time_sec=1.0):
    subprocess.run([
        "ffmpeg", "-y", "-ss", str(time_sec), "-i", video_path,
        "-frames:v", "1", "-q:v", "2", out_path,
    ], check=True)

def main(slug):
    work = pathlib.Path(f"work/{slug}")
    work.mkdir(parents=True, exist_ok=True)
    script = load_script(work / "script.json")

    # 1. TTS
    full_text = " ".join([script["hook"]] + script["body"] + [script["cta"]])
    asyncio.run(synthesize_voiceover(full_text, work / "voiceover.mp3"))

    # 2. Captions
    captions = transcribe_for_captions(str(work / "voiceover.mp3"))
    (work / "captions.json").write_text(json.dumps(captions))

    # 3. Build Remotion props
    props = {
        **script,
        "screenshotPath": str(work / "screenshot.png"),
        "voiceoverPath":  str(work / "voiceover.mp3"),
        "musicPath":      "assets/music_bed.mp3",
        "captions":       captions,
    }
    (work / "props.json").write_text(json.dumps(props))

    # 4. Render
    render_remotion(work / "props.json", work / "raw.mp4")

    # 5. Loudness
    normalize_loudness(work / "raw.mp4", work / "final.mp4")

    # 6. Thumbnail
    make_thumbnail(work / "final.mp4", work / "thumbnail.jpg")

    # 7. Sink to queue
    queue_dir = pathlib.Path(f"queue/{pathlib.Path(slug).name}")
    queue_dir.mkdir(parents=True, exist_ok=True)
    for f in ["final.mp4", "thumbnail.jpg"]:
        (queue_dir / f).write_bytes((work / f).read_bytes())

if __name__ == "__main__":
    import sys; main(sys.argv[1])
```

**5. Render command**

```bash
npx remotion render src/index.ts AINewsReel out/final.mp4 \
  --props=work/2026-06-06-openai-gpt5/props.json \
  --concurrency=8 \
  --codec=h264 \
  --crf=18
```

On an M2 Pro: a 35s 1080×1920 30fps video renders in roughly 15-30s wall-clock. UNVERIFIED for 2026 hardware/Remotion build; benchmark locally.

**6. Playwright tweet screenshot snippet (Source-Capture sub-step)**

```ts
import { chromium } from "playwright";

async function captureTweet(url: string, outPath: string) {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1200, height: 1600 },
    deviceScaleFactor: 2,
  });
  const page = await ctx.newPage();
  await page.goto(url, { waitUntil: "networkidle" });
  // Anti-bot detection: X breaks this monthly. Maintain selectors aggressively.
  const article = await page.waitForSelector('article[data-testid="tweet"]');
  await article.screenshot({ path: outPath });
  await browser.close();
}
```

If X blocks (frequent): fall back to a `<TweetCard>` React component inside Remotion that renders from `source_meta.json` (handle, body text, profile image URL). Less authentic but never breaks.

### Music selection sub-step

Brief here (full layer covers it):

1. Choose track from `assets/music/` library (3-5 pre-curated Uppbeat/YT Audio Library tracks tagged by mood: "tech-news", "hype", "calm-explainer").
2. Mix at -18 LUFS *for the bed* (so the -14 LUFS final is voiceover-dominant).
3. Fade in 0.5s, fade out 0.5s — done in ffmpeg pre-Remotion or via Remotion's `<Audio volume={...}>` with a frame-based volume function.

### Render orchestration

- **Local first** on M-series Mac. ~$0/render. Suitable up to ~50 videos/day.
- **Cloud burst** via Remotion Lambda when local becomes a bottleneck. Anchor and Remotion docs cite ~$0.50/render at scale (UNVERIFIED 2026 — verify at `remotion.dev/lambda`). Budget item only when posting cadence demands it.
- **Caching:** pre-render the music-bed-mixed-only track (it doesn't change per-video); pre-render any static B-roll clips; hash the input props and skip re-render on duplicates.

### Output destination

For a solo manual-posting operator, the simplest sink is:

1. **Local folder** `~/ai-news-shorts/queue/YYYY-MM-DD/{slug}/` — primary.
2. **Synced via iCloud Drive or Dropbox free 2GB** — so the user can pull from phone for IG upload. Cost $0.
3. **Optional:** also write to **Cloudflare R2** ($0 egress) or S3 if a future scheduler integration wants the file by URL. R2 free tier covers 10GB and 1M Class A ops/month — generous for this volume. UNVERIFIED 2026 R2 pricing.

The downstream Queue/Posting layer reads from this folder and surfaces a Notion/Airtable row with `final.mp4` link + `caption.md` content for the user to copy-paste manually.

---

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

| Tier | Stack | Monthly cost | Per-video cost | Effort to set up | Output quality |
|---|---|---|---|---|---|
| **Tier 0 — fully free** | Remotion + Edge TTS + faster-whisper + Playwright + Pexels + YT Audio Library + local render + iCloud sink | **$0** | $0 | 4/5 | 4/5 |
| **Tier 1 — recommended** | Tier 0 + ElevenLabs Starter ($5) | **$5** | ~$0.005-0.02 (ElevenLabs chars) | 4/5 | 4.5/5 |
| **Tier 2 — quality push** | Tier 1 + Epidemic Sound music ($15) + ElevenLabs Creator ($22 — bigger char budget + voice clone) + Storyblocks B-roll ($15) | **~$52** | ~$0.05 | 4/5 | 5/5 |
| **Tier 3 — SaaS-shortcut** | Creatomate ($41) + ElevenLabs ($5) + faster-whisper local | **~$46** | ~$0.05 | 2/5 | 4/5 |
| **Tier 4 — AI-native shortcut** | Submagic ($23) + ElevenLabs ($5) | **~$28** | ~$0.03 | 1/5 | 3.5/5 (template-recognizable, policy-risky) |

All paid prices UNVERIFIED 2026; all to be checked at vendor pricing pages before committing.

---

## Decision matrix

| Criterion | Weight | Path A (Remotion) | Path B (Creatomate) | Path C (Submagic) |
|---|---|---|---|---|
| Recurring cost | 0.25 | 5 ($0-5/mo) | 2 ($46/mo) | 3 ($28/mo) |
| Setup effort (inverted) | 0.10 | 2 (4/5 effort) | 4 (2/5) | 5 (1/5) |
| Output control | 0.20 | 5 | 3 | 1 |
| Lock-in risk (inverted) | 0.15 | 5 (git) | 2 (vendor) | 1 (vendor + style) |
| Policy compliance for YT | 0.20 | 5 (custom commentary card baked in) | 4 | 2 (template-collision risk per claim #10) |
| Determinism / reproducibility | 0.10 | 5 | 3 | 2 |
| **Weighted score** | | **4.45** | **2.95** | **2.30** |

Path A wins decisively on the weighted score. Even if setup-effort weight is doubled, Path A still wins because the recurring-cost and policy-compliance advantages compound.

---

## Failure modes and mitigations

| Failure mode | Likelihood | Impact | Detection | Mitigation |
|---|---|---|---|---|
| **Remotion render error** (component throws, missing asset) | Medium | Stops render | Non-zero exit code | Wrap render in driver script with retry-once + alert; `--log=verbose` for debug; CI test that renders a known-good props.json on every component change |
| **Voiceover desync** (Whisper word timestamps drift on long clips) | Medium | Captions out of sync | Visual QA of first/last 3s | Use `large-v3` not `medium`; chunk transcription per script section; manual override JSON for the rare case |
| **Caption misalignment** (Whisper hallucinates words on silence) | Medium | Captions show non-existent words | Visual QA | VAD pre-filter (`webrtcvad` or Whisper's built-in `vad_filter=True`); drop captions with confidence <0.5 |
| **X screenshot scrape breaks** (Playwright selector dies) | High (claim from anchor §7.4) | No source visual | Empty/mis-cropped screenshot | Fallback to React `<TweetCard>` rendered inside Remotion from `source_meta.json`; quarterly maintenance budget on Playwright selectors |
| **Tweet deleted between capture and render** | Low | Source URL 404s in caption | URL HEAD check | Re-validate URL right before render; if dead, drop the link from caption.md but keep the cached image |
| **Audio loudness wrong on platform** (-14 LUFS off-spec) | Low | Auto-normalised by IG/YT, may sound flat | `ffmpeg -af loudnorm=print_format=json` on output | Always run loudnorm pass; spot-check on phone |
| **Remotion version drift** breaks composition between updates | Medium | Renders fail after `npm i` | Lockfile + CI render test | Pin `remotion@X.Y.Z` in `package.json`; upgrade quarterly with a render-diff check |
| **ElevenLabs character budget exhausted mid-month** | Low | Rest-of-month falls back to Edge TTS | Pre-render character count vs. monthly budget | Track usage in `metadata.json`; auto-fallback to Edge TTS in driver when budget <10% |
| **Music Content ID claim** (anchor §7.4 risk #5) | Low if using Uppbeat/YT Library | Revenue diversion | YT Studio claim notification | Stay on verified-clear libraries; never YouTube-ripped audio |
| **YT marks video "AI-template / inauthentic"** (claim #10) | Medium if commentary card is weak | YPP-ineligible | YT Studio monetization tab | Mandatory `body` array of ≥3 original commentary points; voiceover ≥10s of original analysis; never publish a video with empty `body` |
| **Local Mac runs out of disk** during batch render | Low | Render fails | `df -h` precheck in driver | Driver checks free space > 5GB before kicking off; `out/` cleaned monthly |
| **iCloud sync conflict** when user opens file on phone mid-render | Low | Corrupt MP4 reaches phone | File size mismatch | Render to non-synced `work/` first, only `cp` finished file to synced `queue/` |

---

## Open questions

1. **What does "meaningful difference" actually look like to the YT 2026 reviewer?** (Anchor open question #1.) Is 10s of ElevenLabs narration + a 3-bullet commentary card enough, or does a talking-head insert layer become necessary? Plan: ship 30 days with the current Path A composition, then pull the YPP-eligibility status from YT Studio and adjust. The commentary card width is the cheapest variable to tune.
2. **Is Remotion's personal-use license unchanged in 2026?** UNVERIFIED — needs `remotion.dev/license` re-check. If terms tighten, Motion Canvas is the swap-in.
3. **Should the source visual be a real Playwright screenshot or a self-rendered React tweet card?** Authenticity vs. reliability tradeoff. Anecdotal/UNVERIFIED: real screenshots cue audience trust faster ("this isn't AI-faked"); self-rendered cards never break. Plan: A/B for two weeks.
4. **Is `-14 LUFS` actually the right target for IG and YT in 2026?** UNVERIFIED — anchor digest doesn't pin this. Both platforms normalize, so over-loud bed gets pulled back; the safer rule is "voiceover at -14 integrated, music bed -8 to -10 below voiceover."
5. **Caption styling that maximizes retention?** UNVERIFIED — Submagic-style word-by-word "karaoke" highlighting is the current winner per popular wisdom; needs an A/B test inside Remotion (`@remotion/captions` supports the pattern).
6. **Do we need a face-cam talking-head layer eventually for the YT inauthenticity rule?** Open. The current commentary-card-+-voiceover may suffice; the moment YPP review pushes back, this becomes the next iteration.
7. **Render farm decision point:** at what volume does Remotion Lambda beat local Mac on $/video? Quick math: M-series Mac amortized at ~$0/render once owned; Lambda at ~$0.50/render (UNVERIFIED). Local wins until daily volume exceeds the ~30-min wall-clock budget the user has. Re-evaluate quarterly.
8. **Should the music bed be selected by the LLM** (matching mood to script) **or by the user**? Defer to Music layer; from Asset Assembly's perspective the contract is "pick a path from `assets/music/`."
9. **What's the right thumbnail strategy?** A single ffmpeg-extracted frame is the lazy answer. A separately-designed `Thumbnail.tsx` Remotion composition renders a 1080×1920 still optimized for the IG/YT first-impression card and is probably worth the 30 lines of code. Defer to v2.
10. **Captions sidecar (SRT) for upload-time soft-captions?** Burning captions is mandatory (mute viewing); soft captions on top win on accessibility/search. Driver should write both `final.mp4` (open captions) and `captions.srt` (soft) to the queue folder.
