#!/usr/bin/env bash
# Builds OpenVDB on macOS (Apple silicon) from the source archive pins.json
# pins (openvdb: repository, tag, source_sha512) into a versioned prefix:
#
#   <root>/openvdb-<version>
#
# The shared core library and the NanoVDB headers, Release, against PrismRT's
# oneTBB and the image dependencies' zlib and Zstd (private dependencies of the
# core); no Python, binaries, AX, NanoVDB tools, Houdini or Maya. OpenVDB
# compiles its own reduced Blosc and LZ4, so it needs no Blosc library, and its
# own half type, so it needs no Imath. The licence and the notices of what it
# vendors go to share/licenses/openvdb/. A consumer of the installed prefix
# (scripts/unix/openvdb_check) writes and reads a .vdb and samples it through
# NanoVDB before the prefix is accepted.
#
# Afterwards point PrismRT at it: OpenVDB_DIR=<prefix>/lib/cmake/OpenVDB.
#
#   scripts/macos/build_openvdb_macos.sh --work-dir DIR --root DIR --tbb-root DIR \
#       --image-deps-root DIR [--jobs N]
set -euo pipefail

work="" root="" tbb="" image_root="" jobs=""
while [ $# -gt 0 ]; do
    case "$1" in
        --work-dir) work="$2"; shift 2 ;;
        --root) root="$2"; shift 2 ;;
        --tbb-root) tbb="$2"; shift 2 ;;
        --image-deps-root) image_root="$2"; shift 2 ;;
        --jobs) jobs="$2"; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
fail() { echo "error: $*" >&2; exit 1; }
[ "$(uname)" = "Darwin" ] || fail "build_openvdb_macos.sh builds on macOS"
[ -n "$work" ] && [ -n "$root" ] && [ -n "$tbb" ] && [ -n "$image_root" ] ||
    fail "usage: $0 --work-dir DIR --root DIR --tbb-root DIR --image-deps-root DIR [--jobs N]"
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
abs() { (cd "$1" && pwd -P); }
work=$(mkdir -p "$work" && abs "$work"); root=$(mkdir -p "$root" && abs "$root")
tbb=$(abs "$tbb"); image_root=$(abs "$image_root")
cpus=$(sysctl -n hw.ncpu)
jobs=${jobs:-$(( cpus > 2 ? cpus - 2 : 1 ))}
export MACOSX_DEPLOYMENT_TARGET=14.0
[ -d "$tbb/lib/cmake/TBB" ] || fail "no oneTBB CMake package under $tbb (lib/cmake/TBB)"
[ -f "$image_root/include/zstd.h" ] && [ -f "$image_root/include/zlib.h" ] ||
    fail "no zlib and Zstd under $image_root"

read -r version tag repository sha512 < <(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
o = json.load(open(sys.argv[1]))["openvdb"]
print(o["version"], o["tag"], o["repository"], o["source_sha512"])
EOF
)
prefix="$root/openvdb-$version"
[ ! -e "$prefix" ] || fail "$prefix exists"
# The work tree's and the prefixes' paths in the binaries (__FILE__, debug information) as "src"
# and "deps", not the build machine's directories. CMake takes CFLAGS and CXXFLAGS at configure.
export CFLAGS="-ffile-prefix-map=$work=src -ffile-prefix-map=$root=deps${CFLAGS:+ $CFLAGS}"
export CXXFLAGS="-ffile-prefix-map=$work=src -ffile-prefix-map=$root=deps${CXXFLAGS:+ $CXXFLAGS}"

archive="$work/downloads/openvdb-$tag.tar.gz"
mkdir -p "$work/downloads"
if [ ! -f "$archive" ]; then
    curl -fsSL --retry 2 -o "$archive.part" "https://github.com/$repository/archive/$tag.tar.gz"
    mv "$archive.part" "$archive"
fi
echo "$sha512  $archive" | shasum -a 512 -c --status || fail "$archive does not match its SHA-512 in pins.json"
src="$work/src/openvdb-$version"
rm -rf "$src" "$src.part"
mkdir -p "$src.part"
tar -xzf "$archive" -C "$src.part" --strip-components=1
mv "$src.part" "$src"

echo "== OpenVDB $version -> $prefix (oneTBB $tbb)"
build="$work/build/openvdb"
rm -rf "$build"
# OPENVDB_ENABLE_RPATH would write the install prefix into the library as an rpath: the
# library is found through @rpath, as the stack's others are.
cmake -S "$src" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_INSTALL_PREFIX=$prefix" \
    -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_OSX_ARCHITECTURES=arm64 \
    "-DCMAKE_OSX_DEPLOYMENT_TARGET=$MACOSX_DEPLOYMENT_TARGET" \
    "-DCMAKE_PREFIX_PATH=$tbb;$image_root" "-DTBB_ROOT=$tbb" \
    -DOPENVDB_BUILD_CORE=ON -DOPENVDB_CORE_SHARED=ON -DOPENVDB_CORE_STATIC=OFF \
    -DOPENVDB_BUILD_BINARIES=OFF -DOPENVDB_BUILD_PYTHON_MODULE=OFF -DOPENVDB_BUILD_UNITTESTS=OFF \
    -DOPENVDB_BUILD_DOCS=OFF -DOPENVDB_BUILD_AX=OFF -DOPENVDB_BUILD_HOUDINI_PLUGIN=OFF \
    -DOPENVDB_BUILD_MAYA_PLUGIN=OFF -DOPENVDB_ENABLE_RPATH=OFF -DOPENVDB_ENABLE_UNINSTALL=OFF \
    -DOPENVDB_BUILD_NANOVDB=ON -DNANOVDB_BUILD_TOOLS=OFF -DNANOVDB_BUILD_UNITTESTS=OFF \
    -DNANOVDB_BUILD_EXAMPLES=OFF -DNANOVDB_BUILD_PYTHON_MODULE=OFF -DNANOVDB_USE_OPENVDB=ON \
    -DNANOVDB_USE_BLOSC=OFF -DNANOVDB_USE_CUDA=OFF -DNANOVDB_ALLOW_FETCHCONTENT=OFF \
    -DUSE_ZLIB=ON -DUSE_ZSTD=ON -DUSE_EXR=OFF -DUSE_IMATH_HALF=OFF -DUSE_PNG=OFF -DUSE_AX=OFF \
    -DUSE_CCACHE=OFF -DUSE_PKGCONFIG=OFF \
    > "$work/openvdb.configure.log" 2>&1 || { tail -40 "$work/openvdb.configure.log"; exit 1; }
cmake --build "$build" -j "$jobs" > "$work/openvdb.build.log" 2>&1 || { tail -40 "$work/openvdb.build.log"; exit 1; }
cmake --install "$build" > "$work/openvdb.install.log" 2>&1
licences="$prefix/share/licenses/openvdb"
mkdir -p "$licences"
blosc="$src/ext/blosc/openvdb/ext/blosc"
cp "$src/LICENSE" "$src/ext/THIRD-PARTY.md" "$licences/"
cp "$blosc/LICENSE.txt" "$licences/LICENSE.blosc.txt"
cp "$blosc/LICENSES/FASTLZ.txt" "$licences/LICENSE.fastlz.txt"
cp "$blosc/lz4/LICENSE" "$licences/LICENSE.lz4.txt"

library=$(ls "$prefix"/lib/libopenvdb.*.*.dylib | head -1)
[ -f "$library" ] || fail "no OpenVDB library in $prefix/lib"
minos=$(vtool -show-build "$library" | awk '/minos/ { print $2; exit }')
[ "$minos" = "$MACOSX_DEPLOYMENT_TARGET" ] ||
    fail "$(basename "$library") is built for macOS $minos, not $MACOSX_DEPLOYMENT_TARGET"
# The process loads one oneTBB, zlib and Zstd: OpenVDB links them through @rpath and installs none.
for dependency in libtbb.12 libzstd.1 libz.1; do
    otool -L "$library" | grep -q "@rpath/$dependency\.dylib" ||
        fail "$(basename "$library") does not link $dependency through @rpath"
done
if ls "$prefix/lib" | grep -Eq '^lib(tbb|zstd|z\.)'; then
    fail "$prefix/lib contains a oneTBB, Zstd or zlib library"
fi
[ -f "$prefix/include/nanovdb/NanoVDB.h" ] && [ -f "$prefix/include/nanovdb/tools/CreateNanoGrid.h" ] ||
    fail "no NanoVDB headers in $prefix/include/nanovdb"

# A consumer of the installed prefix, through its CMake config.
check="$work/build/openvdb-check"
rm -rf "$check"
cmake -S "$repo/scripts/unix/openvdb_check" -B "$check" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_ARCHITECTURES=arm64 "-DCMAKE_OSX_DEPLOYMENT_TARGET=$MACOSX_DEPLOYMENT_TARGET" \
    "-DCMAKE_PREFIX_PATH=$prefix;$tbb;$image_root" "-DTBB_ROOT=$tbb" \
    "-DCMAKE_BUILD_RPATH=$prefix/lib;$tbb/lib;$image_root/lib" \
    > "$work/openvdb-check.configure.log" 2>&1 || { tail -40 "$work/openvdb-check.configure.log"; exit 1; }
cmake --build "$check" > "$work/openvdb-check.build.log" 2>&1 || { tail -40 "$work/openvdb-check.build.log"; exit 1; }
"$check/openvdb_check" "$check/check.vdb" || fail "the OpenVDB consumer check failed"
echo "built $prefix"
