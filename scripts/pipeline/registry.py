"""Template registry: discover renderer/templates/*/template.yaml sidecars.

load_templates() globs <templates_dir>/*/template.yaml, validates each against
the template.yaml schema, and returns Template objects sorted by name.
Malformed / schema-invalid sidecars are skipped with a logged warning — never
raised — so one bad template can't break the whole pipeline.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

log = logging.getLogger("pipeline.registry")

VALID_KINDS = ("video", "carousel")
VALID_MEDIA = ("image", "video", "none")
VALID_TEXT_LENGTH = ("short", "medium", "long")
# Canonical set that _RATIO_ALIASES normalizes INTO.  Keep this in sync if you
# ever add a new canonical ratio — _RATIO_ALIASES must map to values in here.
VALID_RATIOS = ("square", "portrait", "vertical")
VALID_ORCHESTRATORS = ("make_video.py", "make_carousel.py", "make_simple_video.py")
VALID_CAROUSEL_KINDS = ("cover", "static", "slide", "screenshot", "reel")

# Maps lowercase string tokens → canonical ratio name.
# YAML parses unquoted 9:16 / 4:5 / 1:1 as sexagesimal integers (556, 245, 61),
# so colon-form keys are NOT listed here — they can never arrive as strings from
# a template.yaml.  The parser coerces each entry with str(r).strip().lower()
# before this lookup so callers see a consistent key type.
# Colon-form shortcuts are a CLI-only convenience; template.yaml MUST use the
# canonical names ("square", "portrait", "vertical") or the word aliases below.
_RATIO_ALIASES = {
    "square": "square",
    "portrait": "portrait",
    "vertical": "vertical",
    "story": "vertical",
    "reel": "vertical",
}


@dataclass(frozen=True)
class TemplateFits:
    media: list[str] = field(default_factory=lambda: list(VALID_MEDIA))
    text_length: list[str] = field(default_factory=lambda: list(VALID_TEXT_LENGTH))
    best_for: str = ""


@dataclass(frozen=True)
class TemplateInputs:
    needs_media: bool = False
    needs_tts: bool = False
    multi_slide: bool = False


@dataclass(frozen=True)
class Template:
    name: str                         # MUST equal the folder name
    kind: str                         # "video" | "carousel"
    orchestrator: str                 # one of VALID_ORCHESTRATORS
    ratios: list[str]                 # subset of VALID_RATIOS; [] means "any"
    fits: TemplateFits
    inputs: TemplateInputs
    path: Path                        # the template folder (renderer/templates/<name>/)
    carousel_kind: str | None = None  # "cover"|"static"|"slide"|"screenshot"|None


def _filter_known(values, allowed, yaml_path, label):
    """Keep only allowed tokens; warn (don't skip) on unknowns."""
    kept = []
    for v in values:
        if v in allowed:
            kept.append(v)
        else:
            log.warning("%s: dropping unknown %s value %r", yaml_path, label, v)
    return kept


def _parse_template(yaml_path: Path) -> Template | None:
    """Parse one template.yaml -> Template, or None (logged) if invalid."""
    folder = yaml_path.parent
    folder_name = folder.name
    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError) as e:
        log.warning("skipping %s: unreadable/invalid YAML: %s", yaml_path, e)
        return None
    if not isinstance(data, dict):
        log.warning("skipping %s: top-level YAML is not a mapping", yaml_path)
        return None

    # name: defaults to folder name; if present it MUST match.
    name = data.get("name", folder_name)
    if name != folder_name:
        log.warning("skipping %s: name %r != folder %r", yaml_path, name, folder_name)
        return None

    # kind (required)
    kind = data.get("kind")
    if kind not in VALID_KINDS:
        log.warning("skipping %s: invalid/missing kind %r", yaml_path, kind)
        return None

    # orchestrator (required)
    orchestrator = data.get("orchestrator")
    if orchestrator not in VALID_ORCHESTRATORS:
        log.warning("skipping %s: invalid/missing orchestrator %r", yaml_path, orchestrator)
        return None

    # carousel_kind: required iff carousel; must be valid.
    carousel_kind = data.get("carousel_kind")
    if kind == "carousel":
        if carousel_kind not in VALID_CAROUSEL_KINDS:
            log.warning("skipping %s: carousel needs valid carousel_kind, got %r",
                        yaml_path, carousel_kind)
            return None
    else:
        carousel_kind = None  # ignore any value on video templates

    # ratios: optional list; normalize aliases, drop unknowns (warn, don't skip).
    # Each entry is coerced to a lowercase string first so integer values
    # (e.g. 556 from YAML's sexagesimal parse of an unquoted 9:16) produce a
    # clear "unknown ratio value '556'" warning rather than silently matching.
    raw_ratios = data.get("ratios") or []
    if not isinstance(raw_ratios, list):
        log.warning("%s: ratios is not a list; treating as [] (any)", yaml_path)
        raw_ratios = []
    ratios = []
    for r in raw_ratios:
        key = str(r).strip().lower()
        canon = _RATIO_ALIASES.get(key)
        if canon is None:
            log.warning("%s: dropping unknown ratio value %r", yaml_path, r)
        elif canon not in ratios:
            ratios.append(canon)

    # fits block (optional, with defaults)
    fits_raw = data.get("fits") or {}
    if not isinstance(fits_raw, dict):
        log.warning("%s: fits is not a mapping; using defaults", yaml_path)
        fits_raw = {}
    media = fits_raw.get("media")
    media = (_filter_known(media, VALID_MEDIA, yaml_path, "fits.media")
             if isinstance(media, list) else list(VALID_MEDIA))
    text_length = fits_raw.get("text_length")
    text_length = (_filter_known(text_length, VALID_TEXT_LENGTH, yaml_path, "fits.text_length")
                   if isinstance(text_length, list) else list(VALID_TEXT_LENGTH))
    best_for = fits_raw.get("best_for", "")
    if not isinstance(best_for, str):
        best_for = ""
    fits = TemplateFits(media=media, text_length=text_length, best_for=best_for)

    # inputs block (optional, with defaults)
    inputs_raw = data.get("inputs") or {}
    if not isinstance(inputs_raw, dict):
        log.warning("%s: inputs is not a mapping; using defaults", yaml_path)
        inputs_raw = {}
    inputs = TemplateInputs(
        needs_media=bool(inputs_raw.get("needs_media", False)),
        needs_tts=bool(inputs_raw.get("needs_tts", False)),
        multi_slide=bool(inputs_raw.get("multi_slide", False)),
    )

    return Template(
        name=folder_name,
        kind=kind,
        orchestrator=orchestrator,
        ratios=ratios,
        fits=fits,
        inputs=inputs,
        path=folder,
        carousel_kind=carousel_kind,
    )


def load_templates(templates_dir: Path) -> list[Template]:
    """Discover templates by globbing <templates_dir>/*/template.yaml.

    Each valid sidecar -> one Template. Malformed/missing/schema-invalid sidecars
    are skipped with a logged warning (never raised). Result is sorted by name.
    """
    templates_dir = Path(templates_dir)
    out: list[Template] = []
    for yaml_path in sorted(templates_dir.glob("*/template.yaml")):
        t = _parse_template(yaml_path)
        if t is not None:
            out.append(t)
    out.sort(key=lambda t: t.name)
    return out
