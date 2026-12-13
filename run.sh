#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v docker >/dev/null || { echo "Docker Engine with Linux containers is required." >&2; exit 1; }
sha256sum --check image.sha256
docker image load -i sqlite-bolt-amd64.tar.gz
mkdir -p rerun
docker run --rm --network none --user "$(id -u):$(id -g)" \
   -v "$PWD/rerun:/results" sqlite-bolt:1.0 "$@"
