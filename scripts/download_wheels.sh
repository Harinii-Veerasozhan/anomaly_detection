#!/usr/bin/env bash
# Downloads every Python package the Docker images need into backend/wheels,
# detector/wheels and notifier/wheels, using the Codespace's own network.
# The Docker builds then install from these folders with no internet access.
# Usage: bash scripts/download_wheels.sh
set -euo pipefail
cd "$(dirname "$0")/.."
for s in backend detector notifier; do
  echo "== $s =="
  mkdir -p "$s/wheels"
  for attempt in 1 2 3; do
    if pip download -r "$s/requirements.txt" -d "$s/wheels" \
        --only-binary=:all: --implementation cp --python-version 3.12 \
        --platform manylinux_2_28_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux2014_x86_64 \
        --default-timeout=120 --retries 10 -q; then
      echo "   ok: $(ls "$s/wheels" | wc -l) packages"; break
    fi
    echo "   attempt $attempt failed, retrying in 20 s..."; sleep 20
    [ "$attempt" = 3 ] && { echo "Could not download packages for $s"; exit 1; }
  done
done
echo "All packages downloaded. Now run: docker compose build"
