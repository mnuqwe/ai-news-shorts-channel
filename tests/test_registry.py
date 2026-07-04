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


def test_load_templates_skips_unparseable_yaml(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    # ": :" + unclosed bracket is not valid YAML.
    _write_template(tmp_path, "broken", "kind: [unterminated\n  : :\n")

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("skipping" in r.message for r in caplog.records)


def test_load_templates_skips_non_mapping_top_level(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    _write_template(tmp_path, "listy", "- just\n- a\n- list\n")

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("not a mapping" in r.message for r in caplog.records)


def test_load_templates_skips_name_mismatch(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    _write_template(
        tmp_path,
        "diy-style",
        "name: WRONG-NAME\nkind: video\norchestrator: make_video.py\n",
    )

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("!= folder" in r.message for r in caplog.records)


def test_load_templates_skips_bad_kind(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    _write_template(tmp_path, "weird", "kind: hologram\norchestrator: make_video.py\n")

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("invalid/missing kind" in r.message for r in caplog.records)


def test_load_templates_skips_bad_orchestrator(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    _write_template(tmp_path, "weird2", "kind: video\norchestrator: make_magic.py\n")

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("invalid/missing orchestrator" in r.message for r in caplog.records)


def test_load_templates_skips_carousel_without_carousel_kind(tmp_path, caplog):
    from scripts.pipeline.registry import load_templates

    _write_template(
        tmp_path,
        "carousel-x",
        "kind: carousel\norchestrator: make_carousel.py\n",
    )

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert templates == []
    assert any("carousel_kind" in r.message for r in caplog.records)


def test_load_templates_one_bad_one_good_keeps_the_good(tmp_path):
    from scripts.pipeline.registry import load_templates

    _write_template(tmp_path, "broken", "kind: nope\norchestrator: nope.py\n")
    _write_template(
        tmp_path,
        "news-reel",
        "kind: video\norchestrator: make_video.py\nratios: [vertical]\n",
    )

    templates = load_templates(tmp_path)

    assert [t.name for t in templates] == ["news-reel"]


# Repo root = two levels up from this test file (tests/ -> repo root).
_REPO_ROOT = Path(__file__).resolve().parents[1]
_TEMPLATES_DIR = _REPO_ROOT / "renderer" / "templates"

# Canonical template set. carousel-reel was added for the Export-to-Reel feature
# (9:16 safe-area single-slide video), driven by make_reel.py via make_carousel.
_EXPECTED = {
    "carousel-cover": ("carousel", "make_carousel.py", "cover"),
    "carousel-static": ("carousel", "make_carousel.py", "static"),
    "carousel-slide": ("carousel", "make_carousel.py", "slide"),
    "carousel-screenshot": ("carousel", "make_carousel.py", "screenshot"),
    "carousel-reel": ("carousel", "make_carousel.py", "reel"),
    "diy-style": ("video", "make_video.py", None),
    "news-reel": ("video", "make_video.py", None),
    "simple-fade": ("video", "make_simple_video.py", None),
    "tweet-frame": ("video", "make_simple_video.py", None),
}


def test_all_real_templates_load():
    from scripts.pipeline.registry import load_templates

    templates = load_templates(_TEMPLATES_DIR)
    by_name = {t.name: t for t in templates}

    # Exactly the expected templates, no more, no fewer.
    assert set(by_name) == set(_EXPECTED), (
        f"loaded {sorted(by_name)} != expected {sorted(_EXPECTED)}"
    )

    for name, (kind, orchestrator, carousel_kind) in _EXPECTED.items():
        t = by_name[name]
        assert t.kind == kind, f"{name}: kind {t.kind!r} != {kind!r}"
        assert t.orchestrator == orchestrator, (
            f"{name}: orchestrator {t.orchestrator!r} != {orchestrator!r}"
        )
        assert t.carousel_kind == carousel_kind, (
            f"{name}: carousel_kind {t.carousel_kind!r} != {carousel_kind!r}"
        )

    # All video templates are vertical; carousels offer all three ratios
    # (BinaryFeed design default is portrait/4:5, listed first).
    for name in ("diy-style", "news-reel", "simple-fade", "tweet-frame", "carousel-reel"):
        assert by_name[name].ratios == ["vertical"], f"{name} ratios"
    for name in ("carousel-cover", "carousel-static", "carousel-slide", "carousel-screenshot"):
        assert set(by_name[name].ratios) == {"square", "portrait", "vertical"}, f"{name} ratios"
        assert by_name[name].ratios[0] == "portrait", f"{name} default ratio"


def test_real_templates_sorted_by_name():
    from scripts.pipeline.registry import load_templates

    templates = load_templates(_TEMPLATES_DIR)
    names = [t.name for t in templates]
    assert names == sorted(names)


def test_ratio_colon_form_in_yaml_is_dropped_with_warning(tmp_path, caplog):
    """Unquoted 9:16 in YAML is parsed as the sexagesimal integer 556, not the
    string '9:16'.  The registry must coerce it to str, fail the alias lookup,
    warn, and drop it — leaving only the valid canonical entry ('square')."""
    from scripts.pipeline.registry import load_templates

    # YAML parses  ratios: [square, 9:16]  as  ['square', 556]
    # (9*60 + 16 = 556 under YAML 1.1 sexagesimal rules).
    _write_template(
        tmp_path,
        "colon-ratio-test",
        """
kind: video
orchestrator: make_video.py
ratios: [square, 9:16]
""",
    )

    with caplog.at_level("WARNING", logger="pipeline.registry"):
        templates = load_templates(tmp_path)

    assert len(templates) == 1
    t = templates[0]
    # Only the canonical "square" survives; the colon-form integer is dropped.
    assert t.ratios == ["square"]
    # A warning must have been emitted for the unknown integer value.
    warning_messages = [r.message for r in caplog.records]
    assert any("dropping unknown ratio" in m for m in warning_messages), (
        f"expected 'dropping unknown ratio' warning, got: {warning_messages}"
    )


def test_ratio_word_alias_story_normalizes_to_vertical(tmp_path):
    """The word alias 'story' must normalize to the canonical 'vertical'."""
    from scripts.pipeline.registry import load_templates

    _write_template(
        tmp_path,
        "story-alias-test",
        """
kind: video
orchestrator: make_video.py
ratios: [story, reel]
""",
    )

    templates = load_templates(tmp_path)

    assert len(templates) == 1
    # Both 'story' and 'reel' map to 'vertical'; deduplicated to one entry.
    assert templates[0].ratios == ["vertical"]
