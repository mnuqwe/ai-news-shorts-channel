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


# ---- dimension probe ------------------------------------------------------
def test_probe_dimensions_missing_file_returns_none():
    # ffprobe can't read a nonexistent file → (None, None), no exception.
    assert mgc._probe_dimensions(Path("/no/such/clip.mp4")) == (None, None)


# ---- fit field normalization ----------------------------------------------
def test_normalize_fit_values():
    assert mgc._normalize_fit("crop") == "crop"
    assert mgc._normalize_fit("blur") == "blur"
    assert mgc._normalize_fit("auto") == "auto"
    assert mgc._normalize_fit("CROP") == "crop"      # case-insensitive
    assert mgc._normalize_fit(" blur ") == "blur"    # trimmed
    assert mgc._normalize_fit(None) == "auto"        # missing → auto
    assert mgc._normalize_fit("garbage") == "auto"   # invalid → auto
    assert mgc._normalize_fit(123) == "auto"         # non-string → auto


# ---- fast-path filtergraph branches ---------------------------------------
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


# ---- production roundup wiring ---------------------------------------------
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
