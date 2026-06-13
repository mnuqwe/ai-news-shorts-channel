from __future__ import annotations


def test_report_alias_importable():
    from scripts.pipeline import Report  # noqa: F401

    # `print` is assignable to Report: print(stage, message, pct) works positionally.
    r: Report = print
    assert callable(r)
