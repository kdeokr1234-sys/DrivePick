#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
TARGET="$ROOT/engine/drivepick_east.so"
TMP=$(mktemp "$ROOT/engine/.drivepick_east.XXXXXX.so")
trap 'rm -f -- "$TMP"' EXIT
"${CXX:-g++}" -std=c++17 -O3 -fPIC -shared \
  "$ROOT/engine/native_search.cpp" -o "$TMP"
mv -- "$TMP" "$TARGET"
printf 'Built %s\n' "$TARGET"
