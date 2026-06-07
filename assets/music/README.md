# Background Music Library

Curated, royalty-free background music tracks consumed by Layer 4 (`scripts/render_post.py`)
when assembling the final 9:16 MP4. The renderer picks one track per post based on the
`music_mood` field set by the Layer 3 drafter.

This directory is intentionally tiny — quality over quantity. 5 tracks total (1-2 per mood)
is enough to avoid audible repetition across a week of consecutive posts.

---

## Where to source

Use only sources that grant **commercial-use rights with no attribution required**
(or with attribution we can satisfy in the post description). Recommended in priority order:

1. **[pixabay.com/music](https://pixabay.com/music/)** — filter "No attribution required".
   Default starting point. Pixabay Content License is permissive for commercial use.
2. **[uppbeat.io](https://uppbeat.io/browse/music)** — free tier requires a YouTube
   credit code per track. Acceptable for YT Shorts; **double-check the credit flow**
   before using on Instagram Reels (no description hyperlinks).
3. **[freemusicarchive.org](https://freemusicarchive.org/)** — filter to **CC0** or
   **CC-BY** licenses. Anything stricter (NC, ND, SA) is a hard no.

**Never** use Spotify rips, YouTube Audio Library tracks (their license is YT-only),
or anything from a "free music for content creators" pack with vague terms.

---

## File naming

- Lowercase kebab-case: `lofi-sunrise-loop.mp3`, `cinematic-tension-build.mp3`
- `.mp3` strongly preferred (smaller, ffmpeg-friendly). `.wav` and `.m4a` also work.
- No spaces, no uppercase, no unicode.
- Avoid the literal substring `PLACEHOLDER` — `pick_music()` filters those out.

---

## Operator workflow

Each time you add a track:

1. **Download** the file from one of the sources above.
2. **Rename** it to lowercase-kebab-case (see above).
3. **Place** it in the matching mood folder under `assets/music/<mood>/`.
4. **Add a row** to `assets/music/license.json` with the full provenance trail.
   Required fields: `filename`, `title`, `artist`, `source_url`, `license`,
   `commercial_use_ok`, `attribution_required`, `downloaded_at` (UTC date).
5. **Delete** the placeholder row from `license.json` once you have at least one real
   track in that folder.

`scripts/audio_helpers.verify_license()` runs at render time and **will refuse to
embed** any track that is not in `license.json` with `commercial_use_ok: true`.

---

## Mood definitions

| Mood      | Vibe                                | Pairs with stories about...                          |
|-----------|-------------------------------------|------------------------------------------------------|
| `chill`   | Lo-fi, ambient, mellow keys         | Research papers, slow-burn product launches          |
| `hype`    | Driving drums, rising energy        | Funding rounds, model launches, benchmark wins       |
| `serious` | Cinematic, slow strings, sparse     | Layoffs, lawsuits, safety incidents, regulation      |
| `neutral` | Corporate-bg, inoffensive (default) | Anything that doesn't clearly fit the above three    |

`neutral` is also the **fallback** when the requested mood folder is empty —
keep at least one neutral track checked in at all times.

---

## Compliance checklist

Before committing a new track:

- [ ] License explicitly grants commercial use
- [ ] `commercial_use_ok: true` in `license.json`
- [ ] If `attribution_required: true`, the attribution string is added to
      `templates/instagram_caption.md` and `templates/youtube_caption.md`
- [ ] Source URL in `license.json` resolves (so we can prove provenance later)
- [ ] File is in the right mood folder

---

## Recommended starting set

Aim for **5 tracks total** to launch:

- 1 × `chill`
- 1 × `hype`
- 1 × `serious`
- 2 × `neutral` (the fallback, so a little extra variety here)

Expand only when you notice the same loop on consecutive days.
