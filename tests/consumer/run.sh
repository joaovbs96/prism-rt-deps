#!/usr/bin/env bash
# Scans an extracted prefix and builds and runs the consumer project against it.
#   tests/consumer/run.sh <prefix>
set -euo pipefail
prefix=$1
here=$(cd "$(dirname "$0")" && pwd)
python "$here/check_prefix.py" "$prefix"
usd=ON; imaging=OFF; mdl=ON
[ -f "$prefix/share/prism-rt-deps/usd-py312.json" ] || [ -f "$prefix/share/prism-rt-deps/usd-nopy.json" ] || usd=OFF
[ -f "$prefix/share/prism-rt-deps/usd-py312.json" ] && imaging=ON
[ -f "$prefix/share/prism-rt-deps/mdl.json" ] || mdl=OFF
build=$(mktemp -d)
cmake -S "$here" -B "$build" -DCMAKE_PREFIX_PATH="$prefix" -DCMAKE_BUILD_TYPE=Release -DCONSUMER_USD=$usd -DCONSUMER_USD_IMAGING=$imaging -DCONSUMER_MDL=$mdl
cmake --build "$build" --config Release
ctest --test-dir "$build" -C Release --output-on-failure
