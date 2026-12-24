#!/usr/bin/env bash
# Builds everything it needs into .demo/ and runs the integration demo. Linux only (network namespaces).
#   ./run_integration_demo.sh          run it and clean up
#   ./run_integration_demo.sh --hold   leave it running and open the quilt companions on 3200 and 3201
# Fetches PCHI and nothing else. Uses what you point it at instead: PCHI_STUDIO_DIR.
# INTEROP=1 also builds pincher and installs cudaclaw and SmartCRDT, and shows them at work. PINCHER_BIN uses one you have.
set -euo pipefail
cd "$(dirname "$0")"
PCHI_REV=1299bede7c8c031c4c922daefd18b345cb0cd726
PINCHER_REV=dbfb527848266b76f5ac5d4437f62c95e4d76543
W="$PWD/.demo"
mkdir -p "$W"

need() { command -v "$1" >/dev/null || { echo "needs $1" >&2; exit 1; }; }
[ "$(uname)" = Linux ] || { echo "This demo needs Linux: it gives each conductor its own network namespace." >&2; exit 1; }
for c in cargo git python3 unshare nsenter; do need "$c"; done

checkout() { # url, commit, folder
  if [ ! -d "$3/.git" ]; then
    git init -q "$3"
    git -C "$3" remote add origin "$1"
  fi
  if [ "$(git -C "$3" rev-parse -q --verify HEAD || true)" != "$2" ]; then
    git -C "$3" fetch -q --depth 1 origin "$2"
    git -C "$3" checkout -q --detach "$2"
  fi
}

if [ -z "${PCHI_STUDIO_DIR:-}" ]; then
  checkout https://github.com/vdmo/pchi-studio "$PCHI_REV" "$W/pchi-studio"
  PCHI_STUDIO_DIR="$W/pchi-studio"
fi
PCHI_STUDIO_DIR="$(cd "$PCHI_STUDIO_DIR" && pwd)"
export PCHI_STUDIO_DIR

echo "Building PCHI (outside its checkout)"
(cd "$PCHI_STUDIO_DIR" && CARGO_TARGET_DIR="$W/target-pchi" cargo build --quiet --locked -p primeswarm-pchi -p pchi-studio-api)
export PCHI_BIN_DIR="$W/target-pchi/debug"

echo "Building si-pchi"
CARGO_TARGET_DIR="$W/target" cargo build --quiet --locked
export SI_PCHI_BIN="$W/target/debug/si-pchi"

if [ -n "${INTEROP:-}" ] && [ -z "${PINCHER_BIN:-}" ]; then
  echo "Building pincher"
  checkout https://github.com/SuperInstance/pincher "$PINCHER_REV" "$W/pincher"
  (cd "$W/pincher" && CARGO_TARGET_DIR="$W/target-pincher" cargo build --quiet --locked -p pincher-cli)
  export PINCHER_BIN="$W/target-pincher/debug/pincher"
fi

echo "Installing the Python plugins"
[ -x "$W/venv/bin/python" ] || python3 -m venv "$W/venv"
"$W/venv/bin/pip" install -q -e ".[dev${INTEROP:+,interop}]"

exec "$W/venv/bin/python" demo/demo.py "$@"
