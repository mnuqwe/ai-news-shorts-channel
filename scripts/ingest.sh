#!/usr/bin/env bash
# Wrapper for scripts/ingest.py — activates the project venv and runs.
#
# Usage:
#   ./scripts/ingest.sh                 # full run, all tiers
#   ./scripts/ingest.sh --tier=hot      # just hot tier
#   ./scripts/ingest.sh --dry-run       # parse but don't write
#
# First-run setup (only once):
#   python3 -m venv .venv
#   .venv/bin/pip install --upgrade pip
#   .venv/bin/pip install feedparser pyyaml python-dateutil
#
set -euo pipefail

# Resolve repo root regardless of where the script is invoked from
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &>/dev/null && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." &>/dev/null && pwd)"
cd "$REPO_ROOT"

# venv check
if [[ ! -d ".venv" ]]; then
  echo "ERROR: .venv not found. First-run setup:"
  echo "  python3 -m venv .venv"
  echo "  .venv/bin/pip install -r requirements.txt"
  exit 1
fi

# Sanity check Docker / RSSHub before relying on it.
# Only matters if any X (Twitter) source is in scope.
# Pass `SKIP_DOCKER_CHECK=1 ./scripts/ingest.sh ...` to suppress.
if [[ "${SKIP_DOCKER_CHECK:-0}" != "1" ]]; then
  if ! command -v docker >/dev/null 2>&1; then
    echo "WARN: docker not on PATH; X (Twitter) sources will fail. Install OrbStack/Docker Desktop." >&2
  elif ! docker ps --filter name=rsshub --format '{{.Names}}' 2>/dev/null | grep -q rsshub; then
    echo "WARN: rsshub container not running. Start with:" >&2
    echo "  cd $REPO_ROOT/infra && docker compose --env-file .env up -d" >&2
    echo "  (X sources will return 0 items until RSSHub is up)" >&2
  fi
fi

# Activate venv and run — pass all CLI args through unchanged.
source .venv/bin/activate
exec python scripts/ingest.py "$@"
