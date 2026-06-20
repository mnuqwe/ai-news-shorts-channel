# Per-Clip Aspect-Ratio Fit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each carousel inner slide a fit mode — `crop` (fill, cut overflow) or `blur` (whole frame sharp over a blurred fill) — with an automatic default that crops near-square clips and blur-fills the rest, honored identically by the fast ffmpeg path and the browser fallback.

**Architecture:** A single pure helper `decide_fit()` in `make_grouped_carousel.py` is the one source of truth for the mode. Both render paths call it (after a one-time ffprobe of the clip's pixel dimensions) and apply the result in their own idiom — an ffmpeg filtergraph branch for the fast path, a CSS `object-fit` branch in the `carousel-slide` template for the browser fallback. A per-slide `fit:` manifest field overrides the auto decision.

**Tech Stack:** Python 3.14, ffmpeg/ffprobe, pytest, HyperFrames (HTML/GSAP template), YAML manifests.

**Spec:** `docs/superpowers/specs/2026-06-20-per-clip-aspect-fit-design.md`

---

## File Structure

| File | Responsibility | Change |
|---|---|---|
| `scripts/make_grouped_carousel.py` | manifest → render orchestration | `decide_fit` + `CROP_LOSS_MAX`; `_probe_dimensions`; parse `fit:`; branch fast-path filtergraph; thread mode into slow path |
| `scripts/make_carousel.py` | one cover/slide → media file | pass `slide.fit` through into post-data (already verbatim; just don't drop it) |
| `renderer/templates/carousel-slide/index.html` | inner-slide layout | boot script sets foreground `object-fit` + hides `.media-bg` from `slide.fit` |
| `scripts/pipeline/engine.py` | autopilot production path | `_write_group_config` stamps `fit: auto` per slide |
| `renderer/templates/TEMPLATES.md` | template docs | document `slide.fit` + manifest `fit:` field |
| `tests/test_aspect_fit.py` | unit tests | `decide_fit`, manifest parsing, production wiring |

The `slide.fit` value flowing through `make_carousel.py`'s `stage_cover` requires no code change there — `content` (the `slide` dict) is already injected into post-data verbatim (see `make_carousel.py:248-258`). Task 4 only adds a guard test to lock that behavior in.

---

## Task 1: `decide_fit()` pure decision helper

**Files:**
- Modify: `scripts/make_grouped_carousel.py` (add constant near line 81 area + function after `_is_video`, ~line 117)
- Test: `tests/test_aspect_fit.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/test_aspect_fit.py`:

```python
"""Unit tests for per-clip aspect-ratio fit decisions."""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import make_grouped_carousel as mgc


# ---- auto decisions against a SQUARE target -------------------------------
def test_auto_square_clip_crops():
    assert mgc.decide_fit(1080, 1080, 1080, 1080) == "crop"


def test_auto_4x5_at_threshold_crops():
    # 4:5 → 20% crop-loss, exactly at CROP_LOSS_MAX → crop
    assert mgc.decide_fit(1080, 1350, 1080, 1080) == "crop"


def test_auto_3x4_blurs():
    # 3:4 → 25% loss > 20% → blur
    assert mgc.decide_fit(1080, 1440, 1080, 1080) == "blur"


def test_auto_portrait_9x16_blurs():
    assert mgc.decide_fit(720, 1280, 1080, 1080) == "blur"


def test_auto_landscape_16x9_blurs():
    assert mgc.decide_fit(1920, 1080, 1080, 1080) == "blur"


# ---- override always wins -------------------------------------------------
def test_override_crop_beats_auto_blur():
    assert mgc.decide_fit(1920, 1080, 1080, 1080, override="crop") == "crop"


def test_override_blur_beats_auto_crop():
    assert mgc.decide_fit(1080, 1080, 1080, 1080, override="blur") == "blur"


def test_override_auto_string_is_auto():
    assert mgc.decide_fit(1920, 1080, 1080, 1080, override="auto") == "blur"


# ---- unknown dims never crop blind ----------------------------------------
def test_unknown_dims_blur():
    assert mgc.decide_fit(0, 0, 1080, 1080) == "blur"
    assert mgc.decide_fit(None, None, 1080, 1080) == "blur"


# ---- a non-square (vertical 9:16) target computes loss correctly ----------
def test_vertical_target_matching_clip_crops():
    assert mgc.decide_fit(1080, 1920, 1080, 1920) == "crop"


def test_vertical_target_square_clip_blurs():
    # square clip into 9:16 slide → 44% loss → blur
    assert mgc.decide_fit(1080, 1080, 1080, 1920) == "blur"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py -q`
Expected: FAIL with `AttributeError: module 'make_grouped_carousel' has no attribute 'decide_fit'`

- [ ] **Step 3: Write minimal implementation**

In `scripts/make_grouped_carousel.py`, add the constant just below the `IMG_EXTS` line (~line 81):

```python
# Auto-fit: crop a slide's media to fill the card only when cropping discards no
# more than this fraction of the frame; beyond it, blur-fill instead. Tuned so a
# square target crops square/4:5 clips and blur-fills portrait/landscape.
CROP_LOSS_MAX = 0.20
```

Then add the function immediately after `_is_video` (~line 118):

```python
def decide_fit(clip_w, clip_h, target_w, target_h, override=None) -> str:
    """Decide how one slide's media fits the card: "crop" or "blur".

    crop  → scale to fill the card, cropping whatever overflows.
    blur  → show the whole frame sharp, centered, over a blurred blown-up fill.

    `override` of "crop"/"blur" forces the result; None or "auto" auto-decides
    by crop-loss (the fraction of the frame a crop-to-fill would discard).
    Unknown clip dimensions (probe failed) → "blur" — never crop blind."""
    if override in ("crop", "blur"):
        return override
    if not clip_w or not clip_h:
        return "blur"
    clip_r = clip_w / clip_h
    targ_r = target_w / target_h
    lo, hi = sorted((clip_r, targ_r))
    crop_loss = 1 - lo / hi
    return "crop" if crop_loss <= CROP_LOSS_MAX else "blur"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py -q`
Expected: PASS (11 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/make_grouped_carousel.py tests/test_aspect_fit.py
git commit -m "feat(carousel): decide_fit() — crop near-square clips, blur the rest"
```

---

## Task 2: `_probe_dimensions()` — read clip pixel size via ffprobe

**Files:**
- Modify: `scripts/make_grouped_carousel.py` (add after `_media_duration`, ~line 131)
- Test: `tests/test_aspect_fit.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_aspect_fit.py`:

```python
def test_probe_dimensions_missing_file_returns_none():
    # ffprobe can't read a nonexistent file → (None, None), no exception.
    assert mgc._probe_dimensions(Path("/no/such/clip.mp4")) == (None, None)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py::test_probe_dimensions_missing_file_returns_none -q`
Expected: FAIL with `AttributeError: ... has no attribute '_probe_dimensions'`

- [ ] **Step 3: Write minimal implementation**

In `scripts/make_grouped_carousel.py`, add after `_media_duration` (~line 131):

```python
def _probe_dimensions(path: Path) -> tuple[int | None, int | None]:
    """Probe a media file's pixel (width, height) via ffprobe; (None, None) if
    unknown. Used to auto-decide crop vs blur-fill for a slide's media."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=p=0:s=x", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        dims = out.stdout.strip().split("x")
        if len(dims) == 2 and dims[0].isdigit() and dims[1].isdigit():
            return int(dims[0]), int(dims[1])
    except Exception:  # noqa: BLE001 — ffprobe missing / unparseable
        pass
    return (None, None)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py -q`
Expected: PASS (12 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/make_grouped_carousel.py tests/test_aspect_fit.py
git commit -m "feat(carousel): _probe_dimensions() reads clip w/h via ffprobe"
```

---

## Task 3: Parse per-slide `fit:` from the manifest and CLI

**Files:**
- Modify: `scripts/make_grouped_carousel.py` — `_slides_from_manifest` (~line 549-580 region, the `slides.append({...})` block) and `_slides_from_args` (the `slides.append(...)` line)
- Test: `tests/test_aspect_fit.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_aspect_fit.py`:

```python
def test_normalize_fit_values():
    assert mgc._normalize_fit("crop") == "crop"
    assert mgc._normalize_fit("blur") == "blur"
    assert mgc._normalize_fit("auto") == "auto"
    assert mgc._normalize_fit("CROP") == "crop"      # case-insensitive
    assert mgc._normalize_fit(" blur ") == "blur"    # trimmed
    assert mgc._normalize_fit(None) == "auto"        # missing → auto
    assert mgc._normalize_fit("garbage") == "auto"   # invalid → auto
    assert mgc._normalize_fit(123) == "auto"         # non-string → auto
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py::test_normalize_fit_values -q`
Expected: FAIL with `AttributeError: ... has no attribute '_normalize_fit'`

- [ ] **Step 3: Write minimal implementation**

In `scripts/make_grouped_carousel.py`, add `_normalize_fit` next to `_normalize_body`:

```python
def _normalize_fit(raw: Any) -> str:
    """Coerce a slide's `fit:` field to one of {"crop","blur","auto"}.

    Anything unrecognized (including None / non-string) → "auto" so the slide
    auto-decides. Case-insensitive and whitespace-tolerant."""
    if isinstance(raw, str):
        val = raw.strip().lower()
        if val in ("crop", "blur", "auto"):
            return val
    return "auto"
```

In `_slides_from_manifest`, extend the `slides.append({...})` dict with `fit`:

```python
        slides.append({
            "media": media,
            "title": entry.get("title") or media.stem.replace("_", " "),
            "body": _normalize_body(entry.get("body")),
            "fit": _normalize_fit(entry.get("fit")),
            "duration": entry.get("duration"),
        })
```

In `_slides_from_args`, add `"fit": "auto"` to its `slides.append(...)`:

```python
        slides.append({"media": media, "title": title, "body": [], "fit": "auto", "duration": None})
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py -q`
Expected: PASS (13 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/make_grouped_carousel.py tests/test_aspect_fit.py
git commit -m "feat(carousel): parse per-slide fit: from manifest (default auto)"
```

---

## Task 4: Resolve the fit per slide and branch the fast ffmpeg path

**Files:**
- Modify: `scripts/make_grouped_carousel.py` — `_composite_video_slide` (signature + filtergraph, lines 305-353) and `_render_one_slide` (resolve mode + pass it down, lines 356-425)
- Test: `tests/test_aspect_fit.py`

- [ ] **Step 1: Write the failing test**

This task's behavior (ffmpeg pixels) isn't unit-testable; instead assert the filtergraph builder picks the right branch. Refactor the filtergraph into a pure helper so it IS testable. Append to `tests/test_aspect_fit.py`:

```python
def test_fast_filtergraph_crop_branch():
    fg = mgc._slide_filtergraph(
        mode="crop", page_bg="0x0a0a0b", card_bg="0x161619",
        cw=1080, ch=1080, cx=20, cy=300, w=1040, h=760,
        duration=10, chroma="0x00FF00",
    )
    assert "force_original_aspect_ratio=increase" in fg
    assert "crop=1040:760" in fg
    assert "gblur" not in fg          # crop has no blur layer
    assert "split" not in fg


def test_fast_filtergraph_blur_branch():
    fg = mgc._slide_filtergraph(
        mode="blur", page_bg="0x0a0a0b", card_bg="0x161619",
        cw=1080, ch=1080, cx=20, cy=300, w=1040, h=760,
        duration=10, chroma="0x00FF00",
    )
    assert "split=2" in fg
    assert "gblur=sigma=24" in fg
    assert "force_original_aspect_ratio=decrease" in fg   # sharp foreground
    assert ":color=0x161619" not in fg                    # no flat-grey pad bars
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py::test_fast_filtergraph_crop_branch -q`
Expected: FAIL with `AttributeError: ... has no attribute '_slide_filtergraph'`

- [ ] **Step 3: Write minimal implementation**

In `scripts/make_grouped_carousel.py`, add a pure filtergraph builder just above `_composite_video_slide`:

```python
def _slide_filtergraph(*, mode: str, page_bg: str, card_bg: str,
                       cw: int, ch: int, cx: int, cy: int, w: int, h: int,
                       duration: int, chroma: str) -> str:
    """Build the ffmpeg filtergraph that drops input [0:v] into the card rect of
    plate [1:v] and keys the chroma out. `mode` picks how the clip fills the card:

      crop → scale to fill the card and crop the overflow (no bars).
      blur → sharp whole frame centered over a blurred, blown-up fill of itself.

    Neither mode produces flat letterbox bars."""
    if mode == "crop":
        card = (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}[card];"
        )
    else:  # blur-fill
        card = (
            f"[0:v]split=2[vbg][vfg];"
            f"[vbg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},gblur=sigma=24[cardbg];"
            f"[vfg]scale={w}:{h}:force_original_aspect_ratio=decrease[cardfg];"
            f"[cardbg][cardfg]overlay=(W-w)/2:(H-h)/2[card];"
        )
    return (
        f"color=c={page_bg}:s={cw}x{ch}:d={duration}[bg];"
        f"{card}"
        f"[bg][card]overlay={cx}:{cy}[withcard];"
        f"[1:v]colorkey={chroma}:0.30:0.10[plate];"
        f"[withcard][plate]overlay=0:0,format=yuv420p[outv]"
    )
```

Note: `card_bg` is accepted for signature stability but unused now that no mode pads — keep the param so callers/tests stay uniform; the test asserts the grey bg color is absent.

Now change `_composite_video_slide` to accept `mode` and delegate. Replace its signature line:

```python
def _composite_video_slide(*, video: Path, plate: Path, card: tuple[int, int, int, int],
                           duration: int, ratio: str, music: Path | None,
                           mode: str, out_path: Path) -> bool:
```

And replace the inline `filtergraph = ( ... )` assignment (lines 321-333) with:

```python
    filtergraph = _slide_filtergraph(
        mode=mode, page_bg=PAGE_BG, card_bg=CARD_BG,
        cw=cw, ch=ch, cx=cx, cy=cy, w=w, h=h,
        duration=duration, chroma=CHROMA_HEX,
    )
```

In `_render_one_slide`, resolve the mode once — place this block immediately after the existing `is_vid = _is_video(media)` line (so `is_vid` is in scope), before the FAST PATH `if` — and pass it into the fast-path call. Add:

```python
    slide_fit: str = slide.get("fit") or "auto"
    target_w, target_h = RATIO_DIMS.get(ratio, (1080, 1080))
    clip_w, clip_h = _probe_dimensions(media) if is_vid else (None, None)
    fit_mode = decide_fit(
        clip_w, clip_h, target_w, target_h,
        override=None if slide_fit == "auto" else slide_fit,
    )
```

Then update the fast-path `_composite_video_slide(...)` call to pass `mode=fit_mode`:

```python
            ok = _composite_video_slide(
                video=media, plate=plate, card=card, duration=duration,
                ratio=ratio, music=music, mode=fit_mode, out_path=out_path,
            )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py -q`
Expected: PASS (15 passed)

- [ ] **Step 5: Commit**

```bash
git add scripts/make_grouped_carousel.py tests/test_aspect_fit.py
git commit -m "feat(carousel): fast path blur-fills or crops per resolved fit (no grey bars)"
```

---

## Task 5: Thread the resolved mode into the browser fallback path

**Files:**
- Modify: `scripts/make_grouped_carousel.py` — slow branch of `_render_one_slide` (the `slide_cfg` dict, ~line 404-411) and `_render_slide_plate` (so the plate carries the same mode — though the plate's green stand-in is mode-agnostic, the slow render uses the real template)
- Test: none new (covered by the live smoke render in Task 8)

- [ ] **Step 1: Add `fit` to the slow-path slide config**

In `_render_one_slide`, in the SLOW PATH branch, the `slide_cfg["slide"]` currently reads `{"heading": slide_title, "body": slide_body}`. Add the resolved mode:

```python
            "slide": {"heading": slide_title, "body": slide_body, "fit": fit_mode},
```

(`fit_mode` is already computed in Task 4's edit, above the fast/slow branch, so it is in scope here.)

- [ ] **Step 2: Verify nothing else references the old shape**

Run: `grep -n '"slide": {' scripts/make_grouped_carousel.py`
Expected: the plate config (`_render_slide_plate`) and this slow-path config. The plate is the frozen overlay only (green stand-in media), so it does not need `fit`; leave it. Confirm the slow-path line now includes `"fit": fit_mode`.

- [ ] **Step 3: Commit**

```bash
git add scripts/make_grouped_carousel.py
git commit -m "feat(carousel): pass resolved fit into browser fallback slide config"
```

---

## Task 6: `carousel-slide` template honors `slide.fit`

**Files:**
- Modify: `renderer/templates/carousel-slide/index.html` — boot script media block (the `isVideo` hydration, ~lines 277-306) and add a `crop` style rule
- Test: none new (live smoke render in Task 8)

- [ ] **Step 1: Read `slide.fit` and apply it in the boot script**

In `renderer/templates/carousel-slide/index.html`, the media block sets the foreground (`#media-img` or the created `#media-video`) and the backdrop (`#media-bg` / `bgVid`). After the `const isVideo = ...` line, add:

```javascript
    const fitMode = (slide.fit === "crop") ? "crop" : "blur";  // default blur
```

After the media elements are wired up (end of the `if (isVideo) { ... } else { ... }` block, before the lockup section), add:

```javascript
    // ---- fit: "crop" fills the card edge-to-edge (object-fit cover) and hides
    //      the blurred backdrop; "blur" (default) keeps the contained foreground
    //      over the blurred fill (the template's standing behavior). ----
    if (fitMode === "crop") {
      const fg = document.getElementById("media-video") || document.getElementById("media-img");
      if (fg) fg.style.objectFit = "cover";
      const bg = document.querySelector(".media-bg");
      if (bg) bg.style.display = "none";
    }
```

Note: the foreground also carries `width/height: 90%` + `border-radius` in CSS. For a true edge-to-edge crop those insets should be removed in crop mode. Extend the block:

```javascript
    if (fitMode === "crop") {
      const fg = document.getElementById("media-video") || document.getElementById("media-img");
      if (fg) {
        fg.style.objectFit = "cover";
        fg.style.width = "100%";
        fg.style.height = "100%";
        fg.style.borderRadius = "0";
      }
      const bg = document.querySelector(".media-bg");
      if (bg) bg.style.display = "none";
    }
```

- [ ] **Step 2: Update the sample post-data to document the field**

In the same file's `<script id="post-data">` block, add `"fit"` to the sample `slide` object so the contract is self-documenting:

```json
  "slide": {
    "heading": "Sci-Hub, reborn",
    "fit": "blur",
    "body": [
      "Her name is Alexandra Elbakyan, and the site is Sci-Hub.",
      "The new AI is called Sci-Bot, and it is still mostly unknown outside academic circles."
    ]
  },
```

- [ ] **Step 3: Render a still-image crop slide to verify the branch**

Run (forces the slow/browser path via an image, with crop):

```bash
mkdir -p /tmp/fit_test/media
ffmpeg -y -hide_banner -loglevel error -f lavfi -i color=c=red:s=1920x1080 -frames:v 1 /tmp/fit_test/media/wide.png
cat > /tmp/fit_test/carousel.yaml <<'YAML'
title: "FIT TEST"
hook: "x"
ratio: square
output: .
slides:
  - media: media/wide.png
    title: "Crop me"
    fit: crop
    body: ["This 16:9 still should fill the square card with no bars."]
YAML
.venv/bin/python scripts/make_grouped_carousel.py --config /tmp/fit_test/carousel.yaml
```

Expected: `DONE: 2/2 slides`. Open `/tmp/fit_test/slide_2.png` — the red fills the whole card (cropped), no grey bars, no blurred frame.

- [ ] **Step 4: Commit**

```bash
git add renderer/templates/carousel-slide/index.html
git commit -m "feat(carousel-slide): honor slide.fit (crop fills card, blur is default)"
```

---

## Task 7: Production roundup stamps `fit: auto`

**Files:**
- Modify: `scripts/pipeline/engine.py` — `_write_group_config` slide dict (~line 549-553)
- Test: `tests/test_aspect_fit.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_aspect_fit.py`:

```python
import yaml


def _make_member(tmp_path, name):
    media = tmp_path / f"{name}.jpg"
    media.write_bytes(b"img")
    return {"id": name, "title": f"{name} thing", "media_path": str(media),
            "draft": {"headline": f"{name} headline", "body_bullets": ["a", "b"]}}


def test_group_config_stamps_fit_auto(tmp_path):
    from scripts.pipeline import engine
    members = [_make_member(tmp_path, "a"), _make_member(tmp_path, "b")]
    cfg_path = engine._write_group_config(
        title="Roundup", members=members, out_dir=tmp_path, ratio="square",
    )
    data = yaml.safe_load(cfg_path.read_text())
    assert len(data["slides"]) == 2
    assert all(s["fit"] == "auto" for s in data["slides"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py::test_group_config_stamps_fit_auto -q`
Expected: FAIL with `KeyError: 'fit'`

- [ ] **Step 3: Write minimal implementation**

In `scripts/pipeline/engine.py`, in `_write_group_config`, extend the slide dict:

```python
        slides.append({
            "media": str(media),
            "title": _member_slide_title(m),
            "body": _member_slide_body(m),
            "fit": "auto",
        })
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_aspect_fit.py::test_group_config_stamps_fit_auto -q`
Expected: PASS

- [ ] **Step 5: Run the full suite for regressions**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: all pass (prior 248 + new aspect-fit tests)

- [ ] **Step 6: Commit**

```bash
git add scripts/pipeline/engine.py tests/test_aspect_fit.py
git commit -m "feat(engine): roundup slides default to fit: auto"
```

---

## Task 8: Document + live smoke render

**Files:**
- Modify: `renderer/templates/TEMPLATES.md` (carousel-slide zone list, YAML example, field-reference table)
- Modify: `scripts/make_grouped_carousel.py` (docstring manifest example — add `fit:`)
- Verify: live render of the films carousel

- [ ] **Step 1: Document `slide.fit` in TEMPLATES.md**

In the `carousel-slide` section's layout-zones list, add a bullet:

```markdown
- **Fit** (`slide.fit`) — how the media fills the card: `crop` (fill edge-to-edge, cut overflow), `blur` (whole frame sharp over a blurred fill), or `auto` (default — crop near-square clips, blur-fill portrait/landscape). No flat letterbox bars in any mode.
```

In the YAML example, add `fit:` to the `slide:` block:

```yaml
slide:
  heading: "Sci-Hub, reborn"     # short, bold lead line above the body (optional)
  fit: auto                      # crop | blur | auto (default auto)
  body:                          # 2-3 sentences: array, OR one blank-line-split string
    - "Her name is Alexandra Elbakyan, and the site is Sci-Hub."
    - "The new AI is called Sci-Bot, and it is still mostly unknown outside academic circles."
```

In the "Config field reference" table, add a row next to `slide.heading`:

```markdown
| `slide.fit` | make_carousel (slide) | Media fit: `crop` \| `blur` \| `auto` (default auto — crop near-square, blur-fill the rest) |
```

Also add the grouped-carousel manifest field — find the `make_grouped_carousel` mention (per-slide `body:`) and note `fit:` is a sibling per-slide field.

- [ ] **Step 2: Update the make_grouped_carousel docstring example**

In `scripts/make_grouped_carousel.py`, the module docstring's manifest example has a `slides:` block. Add `fit:` to one entry:

```python
    slides:
      - media: a.mp4
        title: "Minecraft, from scratch"      # short bold heading
        fit: auto                              # crop | blur | auto (default auto)
        body:                                  # 2-3 supporting sentences (optional)
          - "An entire voxel world built in a weekend."
          - "Terrain, mobs, and crafting, all hand-coded."
```

- [ ] **Step 3: Live smoke render of the films carousel**

The films manifest's three clips are 9:16, 9:16, 16:9 — all blur under `auto`. To exercise BOTH branches, temporarily force the Kung Fu Panda (16:9) slide to `crop`:

```bash
.venv/bin/python scripts/make_grouped_carousel.py --config output/projects/mainstream-remade-by-ai/carousel.yaml
ffmpeg -y -hide_banner -loglevel error -ss 1 -i output/projects/mainstream-remade-by-ai/slide_5.mp4 -frames:v 1 /tmp/kfp_blur.png
```

Open `/tmp/kfp_blur.png`: the 16:9 clip should now show as a sharp centered frame over a blurred fill — NO flat grey bars (the original bug). Then add `fit: crop` to that slide in `carousel.yaml`, re-render, and confirm `/tmp/kfp_blur.png` fills the card edge-to-edge (cropped). Revert the `fit: crop` edit (leave the manifest on `auto`) after confirming.

- [ ] **Step 4: Commit**

```bash
git add renderer/templates/TEMPLATES.md scripts/make_grouped_carousel.py
git commit -m "docs: document slide.fit per-clip aspect-ratio fit"
```

---

## Self-Review Notes

- **Spec coverage:** decision fn (T1), dims probe (T2), `fit:` override + default auto (T3), fast-path apply (T4), slow-path thread (T5), template apply (T6), production auto (T7), docs + smoke (T8). All spec sections mapped.
- **Type consistency:** `decide_fit(clip_w, clip_h, target_w, target_h, override)` and `_slide_filtergraph(mode=...)` and the slide dict key `"fit"` are used identically across tasks. `fit_mode` is computed once in T4 and reused in T5.
- **Known nuance:** the fast path's blur sigma (24) matches the new fast-path code; the template's CSS blur (`blur(30px)`) is the browser path's own value — they need not match exactly since they're different engines, and both produce a blurred fill (no bars), which is the requirement.
