#!/usr/bin/env bash
# Scans an extracted prefix and builds and runs the consumer project against it.
#   tests/consumer/run.sh <prefix>
set -euo pipefail
prefix=$1
here=$(cd "$(dirname "$0")" && pwd)
python "$here/check_prefix.py" "$prefix"
usd=ON; imaging=OFF; mdl=ON; openvdb=OFF
[ -f "$prefix/share/prism-rt-deps/usd-py312.json" ] || [ -f "$prefix/share/prism-rt-deps/usd-nopy.json" ] || usd=OFF
[ -f "$prefix/share/prism-rt-deps/usd-py312.json" ] && imaging=ON
[ -f "$prefix/share/prism-rt-deps/mdl.json" ] || mdl=OFF
[ -f "$prefix/share/prism-rt-deps/openvdb.json" ] && openvdb=ON
python=$prefix
[ -f "$prefix/python/python.exe" ] && python=$prefix/python
build=$(mktemp -d)
# Without the <Package>_ROOT variables of the machine, which CMake reads before CMAKE_PREFIX_PATH.
cmake -S "$here" -B "$build" -DCMAKE_PREFIX_PATH="$prefix" -DPython3_ROOT_DIR="$python" -DCMAKE_FIND_USE_PACKAGE_ROOT_PATH=OFF \
    -DCMAKE_BUILD_TYPE=Release -DCONSUMER_USD=$usd -DCONSUMER_USD_IMAGING=$imaging -DCONSUMER_MDL=$mdl \
    -DCONSUMER_OPENVDB=$openvdb
cmake --build "$build" --config Release
ctest --test-dir "$build" -C Release --output-on-failure
