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
