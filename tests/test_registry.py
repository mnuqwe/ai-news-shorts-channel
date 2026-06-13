"""Tests for scripts.pipeline package + registry.load_templates."""
from __future__ import annotations

from pathlib import Path


def test_pipeline_package_exports_report_alias():
    import scripts.pipeline as pipeline

    # The Report callback alias is the one communication contract.
    assert hasattr(pipeline, "Report")


def _write_template(dir_path: Path, name: str, body: str) -> None:
    d = dir_path / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "template.yaml").write_text(body, encoding="utf-8")


def test_load_templates_happy_path(tmp_path):
    from scripts.pipeline.registry import Template, load_templates

    _write_template(
        tmp_path,
        "carousel-slide",
        """
name: carousel-slide
kind: carousel
orchestrator: make_carousel.py
carousel_kind: slide
ratios: [square, portrait, vertical]
fits:
  media: [image, video]
  text_length: [short, medium]
  best_for: "swipeable inner content page"
inputs:
  needs_media: true
  needs_tts: false
  multi_slide: true
""",
    )

    templates = load_templates(tmp_path)

    assert len(templates) == 1
    t = templates[0]
    assert isinstance(t, Template)
    assert t.name == "carousel-slide"
    assert t.kind == "carousel"
    assert t.orchestrator == "make_carousel.py"
    assert t.carousel_kind == "slide"
    assert t.ratios == ["square", "portrait", "vertical"]
    assert t.fits.media == ["image", "video"]
    assert t.fits.text_length == ["short", "medium"]
    assert t.fits.best_for == "swipeable inner content page"
    assert t.inputs.needs_media is True
    assert t.inputs.needs_tts is False
    assert t.inputs.multi_slide is True
    assert t.path == tmp_path / "carousel-slide"


def test_load_templates_defaults_when_optional_fields_absent(tmp_path):
    from scripts.pipeline.registry import load_templates

    _write_template(
        tmp_path,
        "diy-style",
        """
kind: video
orchestrator: make_video.py
""",
    )

    templates = load_templates(tmp_path)

    assert len(templates) == 1
    t = templates[0]
    # name defaults to the folder name when YAML omits it
    assert t.name == "diy-style"
    assert t.carousel_kind is None
    # ratios default to [] ("any")
    assert t.ratios == []
    # fits defaults: all media, all text lengths, empty best_for
    assert t.fits.media == ["image", "video", "none"]
    assert t.fits.text_length == ["short", "medium", "long"]
    assert t.fits.best_for == ""
    # inputs default to all False
    assert t.inputs.needs_media is False
    assert t.inputs.needs_tts is False
    assert t.inputs.multi_slide is False
