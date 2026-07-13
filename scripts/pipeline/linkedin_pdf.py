#!/usr/bin/env python3
"""linkedin_pdf.py — assemble rendered carousel slides into a LinkedIn PDF.

LinkedIn has no organic carousel format; the equivalent is a PDF "document
post" that renders as a swipeable flipbook in the feed. This module takes a
finished batch dir (cover.png/slide_N.png|mp4) and produces
<batch>/linkedin/<slug>.pdf at the slides' native aspect ratio.

No PDF library is needed: Playwright + Chromium (already project deps for
screenshot capture) print a paginated HTML file via page.pdf(). Video slides
contribute a representative frame extracted with ffmpeg, since LinkedIn
renders any embedded media as a static image anyway.

Never raises from build_linkedin_pdf(): the PDF is a best-effort sidecar and
must not fail a render.
"""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger("linkedin_pdf")

_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
# 1080x1350 (4:5 portrait) is the pipeline's slide size and the 2025-26
# recommended shape for LinkedIn document carousels — reused as-is.
_PAGE_W, _PAGE_H = 1080, 1350


def _slug(title: str, max_len: int = 60) -> str:
    """A filesystem/URL-safe slug. The PDF filename is the document post's
    public title on LinkedIn, so make it read like one."""
    s = re.sub(r"[^A-Za-z0-9]+", "-", (title or "").strip()).strip("-").lower()
    return (s[:max_len].rstrip("-")) or "binaryfeed"


def _frame_from_video(video: Path, dest: Path, at_sec: float = 3.0) -> bool:
    """Extract a representative frame as PNG. Returns success."""
    for ss in (at_sec, 1.0, 0.0):
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-ss", f"{ss:.2f}", "-i", str(video),
             "-frames:v", "1", "-q:v", "2", str(dest)],
            capture_output=True, timeout=30,
        )
        if dest.exists() and dest.stat().st_size > 0:
            return True
    return False


def _ordered_slide_files(batch_dir: Path) -> list[Path]:
    """The batch's final renders in reading order: cover first, then slide_N
    ascending. One file per stem (the render invariant); when both a video and
    an image somehow coexist, prefer the image (PDFs are static)."""
    by_stem: dict[str, Path] = {}
    for p in batch_dir.iterdir():
        if not p.is_file():
            continue
        stem_ok = p.stem == "cover" or re.fullmatch(r"slide_\d+", p.stem)
        if not stem_ok:
            continue
        cur = by_stem.get(p.stem)
        if cur is None or (cur.suffix.lower() in _VIDEO_EXTS
                           and p.suffix.lower() not in _VIDEO_EXTS):
            by_stem[p.stem] = p

    def order(stem: str) -> int:
        return 1 if stem == "cover" else int(stem.split("_")[1]) + 1

    return [by_stem[s] for s in sorted(by_stem, key=order)]


def _page_images(batch_dir: Path, work: Path) -> list[Path]:
    """Resolve every slide to a static PNG page (extracting video frames)."""
    pages: list[Path] = []
    for f in _ordered_slide_files(batch_dir):
        if f.suffix.lower() in _VIDEO_EXTS:
            frame = work / f"{f.stem}_frame.png"
            if _frame_from_video(f, frame):
                pages.append(frame)
            else:
                log.warning("[linkedin-pdf] no frame from %s; slide skipped", f.name)
        else:
            pages.append(f)
    return pages


def _html_for_pages(pages: list[Path]) -> str:
    imgs = "\n".join(
        f'<img src="{p.resolve().as_uri()}">' for p in pages
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
  @page {{ size: {_PAGE_W}px {_PAGE_H}px; margin: 0; }}
  html, body {{ margin: 0; padding: 0; }}
  img {{ display: block; width: {_PAGE_W}px; height: {_PAGE_H}px;
         object-fit: cover; page-break-after: always; }}
  img:last-child {{ page-break-after: auto; }}
</style></head><body>{imgs}</body></html>"""


def build_linkedin_pdf(batch_dir: Path, title: str) -> Path | None:
    """Assemble <batch_dir>'s rendered slides into linkedin/<slug>.pdf.

    Returns the PDF path, or None on any failure (logged, never raised)."""
    try:
        batch_dir = Path(batch_dir)
        with tempfile.TemporaryDirectory(prefix="li_pdf_") as tmp:
            work = Path(tmp)
            pages = _page_images(batch_dir, work)
            if not pages:
                log.warning("[linkedin-pdf] no rendered slides in %s", batch_dir)
                return None
            html_path = work / "deck.html"
            html_path.write_text(_html_for_pages(pages), encoding="utf-8")

            out_dir = batch_dir / "linkedin"
            out_dir.mkdir(parents=True, exist_ok=True)
            pdf_path = out_dir / f"binaryfeed-{_slug(title)}.pdf"
            # one PDF per batch: a retitled batch must not leave a stale sibling
            for old in out_dir.glob("*.pdf"):
                if old != pdf_path:
                    old.unlink(missing_ok=True)

            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page()
                    page.goto(html_path.as_uri())
                    page.wait_for_load_state("networkidle")
                    page.pdf(path=str(pdf_path), prefer_css_page_size=True,
                             print_background=True)
                finally:
                    browser.close()
            log.info("[linkedin-pdf] %d pages → %s", len(pages),
                     pdf_path.relative_to(batch_dir))
            return pdf_path
    except Exception as e:  # noqa: BLE001 — best-effort sidecar, never fatal
        log.warning("[linkedin-pdf] failed: %s", e)
        return None
