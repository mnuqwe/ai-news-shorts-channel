#!/usr/bin/env python3
"""llm.py — one place to pick the CHEAP model for the `claude` CLI fallback.

All of BinaryFeed's text generation (captions, reel/cover/slide headings, titles,
ranking) is LOW-EFFORT and must NOT run on the expensive session model. When
ANTHROPIC_API_KEY is unset the code falls back to the `claude -p` CLI, which in
this ASBX/Bedrock ("Cecelia") environment takes its model from
`~/.claude/settings.json` with `enforceAvailableModels: true`. Because of that:

  * `--model sonnet` is SILENTLY IGNORED (verified via `--output-format json` →
    `modelUsage` still showed claude-opus-4-8).
  * The mechanism that actually works is `--settings` with the model, its Bedrock
    override, and `enforceAvailableModels: false`.

`cli_model_args()` returns the exact CLI args to splice into a `claude -p` call so
the fallback runs on a cheap model instead of Opus/Fable. If the environment ever
changes so `--settings` isn't honored, this is the ONE place to fix it.
"""
from __future__ import annotations

import json

# Cheap model for low-effort text. Sonnet 5 is in this env's availableModels.
CHEAP_MODEL = "claude-sonnet-5"
# Its Bedrock id (matches the global.anthropic.* form used in settings.json).
_CHEAP_MODEL_BEDROCK = "global.anthropic.claude-sonnet-5"


def cli_model_args(model: str = CHEAP_MODEL,
                   bedrock_id: str = _CHEAP_MODEL_BEDROCK) -> list[str]:
    """Return `["--settings", "<json>"]` that forces `claude -p` onto `model`.

    Splice into a CLI call, e.g.:
        subprocess.run(["claude", "-p", *cli_model_args(), prompt], ...)
        subprocess.run(["claude", "-p", *cli_model_args()], input=prompt, ...)

    The JSON carries the model + its Bedrock override and disables
    enforceAvailableModels so the wrapper honors the choice instead of pinning
    the session default (Opus 4.8)."""
    settings = {
        "model": model,
        "modelOverrides": {model: bedrock_id},
        "enforceAvailableModels": False,
    }
    return ["--settings", json.dumps(settings)]
