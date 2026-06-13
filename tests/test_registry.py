"""Tests for scripts.pipeline package + registry.load_templates."""
from __future__ import annotations

from pathlib import Path


def test_pipeline_package_exports_report_alias():
    import scripts.pipeline as pipeline

    # The Report callback alias is the one communication contract.
    assert hasattr(pipeline, "Report")
