#!/usr/bin/env bash
# Checks what is built in against the projects it stands in for. Run `INTEROP=1 ./run_integration_demo.sh` first.
set -euo pipefail
cd "$(dirname "$0")/.."
export INTEROP=1 PCHI_STUDIO_DIR="${PCHI_STUDIO_DIR:-$PWD/.demo/pchi-studio}" PINCHER_BIN="${PINCHER_BIN:-$PWD/.demo/target-pincher/debug/pincher}"

.demo/venv/bin/pytest -q interop pchi-agent-mcp-adapter
(cd interop/constraint-theory && CARGO_TARGET_DIR="$PWD/../../.demo/target-interop" cargo test --quiet --locked)

quilt=pchi-quilt-companion/web-src/src/quilt
commit=$(grep -oE "[0-9a-f]{40}" "$quilt/README.md")
theirs=$(mktemp -d)
trap 'rm -rf "$theirs"' EXIT
git init -q "$theirs"
git -C "$theirs" fetch -q --depth 1 https://github.com/SuperInstance/quilt-canvas "$commit"
git -C "$theirs" checkout -q FETCH_HEAD
for f in index fabric view viridis; do diff "$theirs/src/$f.ts" "$quilt/$f.ts"; done
echo "All of them agree."
