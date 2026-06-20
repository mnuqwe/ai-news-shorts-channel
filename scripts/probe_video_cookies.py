#!/usr/bin/env python3
"""Diagnostic: which yt-dlp cookie source actually downloads a v.redd.it video?

Runs yt-dlp once per cookie source (safari/firefox/none) against a Reddit
post, in SIMULATE mode (-s, no file written), and reports which succeed/fail and
why. This mirrors download_video_ytdlp()'s order but tests each independently so
we KNOW which one works instead of inferring. Chrome is excluded — decrypting its
cookie store triggers a macOS "Chrome Safe Storage" Keychain prompt.

Usage:
    .venv/bin/python scripts/probe_video_cookies.py <reddit_post_url>
"""
from __future__ import annotations

import subprocess
import sys


def probe(url: str, browser: str | None) -> tuple[bool, str]:
    cmd = ["yt-dlp", "-s", "--no-playlist", "--no-warnings",
           "-f", "bestvideo+bestaudio/best"]
    if browser:
        cmd += ["--cookies-from-browser", browser]
    cmd += [url]
    label = browser or "no-cookies"
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return False, "timeout (90s)"
    if p.returncode == 0:
        # last line of stdout usually names the resolved format/title
        tail = (p.stdout.strip().splitlines() or ["(no stdout)"])[-1]
        return True, tail[:200]
    err = (p.stderr.strip().splitlines() or ["(no stderr)"])[-1]
    return False, err[:200]


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: probe_video_cookies.py <reddit_url>", file=sys.stderr)
        return 2
    url = sys.argv[1]
    print(f"Probing cookie sources for: {url}\n")
    # Chrome excluded — its cookie store triggers a macOS Keychain prompt.
    order = ["safari", "firefox", None]
    first_success = None
    for b in order:
        ok, detail = probe(url, b)
        label = b or "no-cookies"
        mark = "OK  " if ok else "FAIL"
        print(f"[{mark}] {label:11} — {detail}")
        if ok and first_success is None:
            first_success = label
    print()
    if first_success:
        print(f"==> download_video_ytdlp() would succeed via: {first_success} "
              f"(first OK in safari→firefox→none order)")
    else:
        print("==> NO cookie source works — video would fail to download.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
