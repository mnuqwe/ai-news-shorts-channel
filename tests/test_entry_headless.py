# tests/test_entry_headless.py
"""Unit tests for scripts/autopilot.py — build_parser and build_sources helpers.

These tests exercise the thin entry-point module ONLY:
  - build_parser()    : argument parsing
  - build_sources()   : sources dict construction from parsed args
  - _strip_sub_prefix : the r/ prefix strip helper (r/rust -> rust, not ust)

No Playwright, no TUI, no engine calls — all real I/O helpers are replaced with
monkeypatches where needed.
"""
from __future__ import annotations

import importlib
import sys
import types


# ---------------------------------------------------------------------------
# Helpers to import the module under test without side effects
# ---------------------------------------------------------------------------

def _import_autopilot():
    """Import (or reload) scripts.autopilot so we always get the new code."""
    import scripts.autopilot as mod
    return mod


# ---------------------------------------------------------------------------
# F.1 / F.2 — build_parser
# ---------------------------------------------------------------------------

class TestBuildParser:
    def setup_method(self):
        self.mod = _import_autopilot()
        self.parser = self.mod.build_parser()

    def test_default_no_tui_is_false(self):
        args = self.parser.parse_args([])
        assert args.no_tui is False

    def test_no_tui_flag(self):
        args = self.parser.parse_args(["--no-tui"])
        assert args.no_tui is True

    def test_default_subreddits_none(self):
        args = self.parser.parse_args([])
        assert args.subreddits is None

    def test_subreddits_flag(self):
        args = self.parser.parse_args(["--subreddits", "LocalLLaMA,MachineLearning"])
        assert args.subreddits == "LocalLLaMA,MachineLearning"

    def test_default_limit(self):
        args = self.parser.parse_args([])
        assert args.limit == 8

    def test_limit_flag(self):
        args = self.parser.parse_args(["--limit", "5"])
        assert args.limit == 5

    def test_post_url_default_none(self):
        args = self.parser.parse_args([])
        assert args.post_url is None

    def test_post_url_flag(self):
        url = "https://reddit.com/r/LocalLLaMA/comments/abc/title/"
        args = self.parser.parse_args(["--post-url", url])
        assert args.post_url == url

    def test_verbose_default_false(self):
        args = self.parser.parse_args([])
        assert args.verbose is False

    def test_verbose_flag(self):
        args = self.parser.parse_args(["-v"])
        assert args.verbose is True

    def test_rss_default_false(self):
        args = self.parser.parse_args([])
        assert args.rss is False

    def test_rss_flag(self):
        args = self.parser.parse_args(["--rss"])
        assert args.rss is True


# ---------------------------------------------------------------------------
# F.3 — _strip_sub_prefix (the r/ prefix helper)
# ---------------------------------------------------------------------------

class TestStripSubPrefix:
    def setup_method(self):
        self.mod = _import_autopilot()

    def test_strips_r_slash_prefix(self):
        assert self.mod._strip_sub_prefix("r/LocalLLaMA") == "LocalLLaMA"

    def test_no_op_when_no_prefix(self):
        assert self.mod._strip_sub_prefix("MachineLearning") == "MachineLearning"

    def test_rust_not_mangled(self):
        # CRITICAL: r/rust -> rust, NOT ust (lstrip would mangle it)
        assert self.mod._strip_sub_prefix("r/rust") == "rust"

    def test_reddits_not_mangled(self):
        # starts with r but no slash — leave alone
        assert self.mod._strip_sub_prefix("reddit") == "reddit"

    def test_r_slash_at_start_only(self):
        # Only the leading r/ is stripped; interior r/ is kept
        assert self.mod._strip_sub_prefix("r/r/nested") == "r/nested"


# ---------------------------------------------------------------------------
# F.3 — build_sources
# ---------------------------------------------------------------------------

class TestBuildSources:
    def setup_method(self):
        self.mod = _import_autopilot()
        self.parser = self.mod.build_parser()

    def _parse(self, argv):
        return self.parser.parse_args(argv)

    def test_default_uses_default_subreddits(self):
        args = self._parse([])
        sources = self.mod.build_sources(args)
        assert isinstance(sources["reddit_subs"], list)
        assert len(sources["reddit_subs"]) > 0
        # All entries should be bare subreddit names (no r/ prefix)
        for sub in sources["reddit_subs"]:
            assert not sub.startswith("r/"), f"r/ prefix not stripped: {sub}"

    def test_custom_subreddits_parsed(self):
        args = self._parse(["--subreddits", "LocalLLaMA,MachineLearning"])
        sources = self.mod.build_sources(args)
        assert "LocalLLaMA" in sources["reddit_subs"]
        assert "MachineLearning" in sources["reddit_subs"]

    def test_r_slash_prefix_stripped_from_custom(self):
        args = self._parse(["--subreddits", "r/LocalLLaMA,r/rust"])
        sources = self.mod.build_sources(args)
        assert "LocalLLaMA" in sources["reddit_subs"]
        assert "rust" in sources["reddit_subs"]
        # "ust" would appear if lstrip("r/") were used
        assert "ust" not in sources["reddit_subs"]

    def test_post_url_in_sources(self):
        url = "https://reddit.com/r/LocalLLaMA/comments/abc/title/"
        args = self._parse(["--post-url", url])
        sources = self.mod.build_sources(args)
        assert sources["pasted_url"] == url

    def test_no_post_url_pasted_url_none(self):
        args = self._parse([])
        sources = self.mod.build_sources(args)
        assert sources["pasted_url"] is None

    def test_rss_flag_enables_rss_feeds(self):
        args = self._parse(["--rss"])
        sources = self.mod.build_sources(args)
        assert sources["rss_feeds"] is True

    def test_rss_default_false(self):
        args = self._parse([])
        sources = self.mod.build_sources(args)
        assert sources["rss_feeds"] is False

    def test_post_url_sets_empty_reddit_subs(self):
        # When --post-url is given, reddit scraping is skipped
        url = "https://reddit.com/r/LocalLLaMA/comments/abc/title/"
        args = self._parse(["--post-url", url])
        sources = self.mod.build_sources(args)
        assert sources["reddit_subs"] == []

    def test_sources_keys_present(self):
        args = self._parse([])
        sources = self.mod.build_sources(args)
        assert "reddit_subs" in sources
        assert "rss_feeds" in sources
        assert "pasted_url" in sources
        assert "limit" in sources

    def test_limit_default_in_sources(self):
        args = self._parse([])
        sources = self.mod.build_sources(args)
        assert sources["limit"] == 8

    def test_limit_flag_propagates_to_sources(self):
        args = self._parse(["--limit", "3"])
        sources = self.mod.build_sources(args)
        assert sources["limit"] == 3
