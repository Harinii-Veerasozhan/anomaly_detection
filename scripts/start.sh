#!/usr/bin/env bash
# Keep the legacy entry point aligned with the automatic setup.
set -euo pipefail
cd "$(dirname "$0")/.."
exec bash run.sh "$@"
