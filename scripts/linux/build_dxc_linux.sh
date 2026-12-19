#!/usr/bin/env bash
# Builds DXC (the HLSL compiler the GPU devices run) on Linux from the
# DirectXShaderCompiler commit the Vulkan SDK of pins.json ships
# (dxc.commit), with that SDK's build options (LunarG's vulkansdk script:
# PredefinedParams.cmake, no LLVM tools), into a versioned prefix:
#
#   <root>/dxc-vulkansdk-<version>/bin/dxc, lib/libdxcompiler.so, share/licenses/dxc/LICENSE.TXT
#
# For machines whose C library is older than the one the SDK's binaries need
# (its libdxcompiler.so needs glibc 2.29), such as the manylinux_2_28 image
# the wheels are built in. The sources and their submodules are cloned from
# GitHub at that commit.
#
#   scripts/linux/build_dxc_linux.sh <work dir> <root> [jobs] [link jobs]
set -euo pipefail

if [ $# -lt 2 ]; then
    echo "usage: $0 <work dir> <root> [jobs] [link jobs]" >&2
    exit 2
fi
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mkdir -p "$1" && cd "$1" && pwd)
root=$(mkdir -p "$2" && cd "$2" && pwd)
jobs=${3:-$(( $(nproc) > 2 ? $(nproc) - 2 : 1 ))}
# Each LLVM link needs a few GB.
link_jobs=${4:-2}

read -r sdk_version repository commit < <(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
print(d["vulkan_sdk"]["version"], d["dxc"]["repository"], d["dxc"]["commit"])
EOF
)
prefix="$root/dxc-vulkansdk-$sdk_version"
[ ! -e "$prefix" ] || { echo "error: $prefix exists" >&2; exit 1; }

src="$work/src/DirectXShaderCompiler"
rm -rf "$src"
git init --quiet "$src"
git -C "$src" fetch --quiet --depth 1 "https://github.com/$repository" "$commit"
git -C "$src" -c advice.detachedHead=false checkout --quiet FETCH_HEAD
[ "$(git -C "$src" rev-parse HEAD)" = "$commit" ] || { echo "error: $src is not at $commit" >&2; exit 1; }
git -C "$src" submodule update --quiet --init --recursive --depth 1
echo "== DXC $commit -> $prefix"

# The SDK's script also sets HLSL_COPY_GENERATED_SOURCES, which regenerates the in-tree generated
# sources with clang-format and copies them where they differ; at the commit they are current, so
# the sources compiled are the same without it (and without clang-format).
start=$(date +%s)
build="$work/build/dxc"
rm -rf "$build"
# The work tree's path in the binaries (__FILE__) as "src", not the build machine's directory.
export CFLAGS="-ffile-prefix-map=$work=src${CFLAGS:+ $CFLAGS}"
export CXXFLAGS="-ffile-prefix-map=$work=src${CXXFLAGS:+ $CXXFLAGS}"
cmake -S "$src" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_LIBDIR=lib \
    -DLLVM_BUILD_TOOLS=OFF "-DLLVM_PARALLEL_LINK_JOBS=$link_jobs" \
    -C "$src/cmake/caches/PredefinedParams.cmake" "-DCMAKE_INSTALL_PREFIX=$work/install" \
    > "$work/dxc.configure.log" 2>&1 || { tail -40 "$work/dxc.configure.log"; exit 1; }
cmake --build "$build" -j "$jobs" --target dxc dxcompiler > "$work/dxc.build.log" 2>&1 ||
    { grep -E 'error:|FAILED' "$work/dxc.build.log" | head -20; exit 1; }
mkdir -p "$prefix.part/bin" "$prefix.part/lib"
cp "$build/bin/dxc" "$prefix.part/bin/"
cp -P "$build"/lib/libdxcompiler.so* "$prefix.part/lib/"
mkdir -p "$prefix.part/share/licenses/dxc"
cp "$src/LICENSE.TXT" "$prefix.part/share/licenses/dxc/"
mv "$prefix.part" "$prefix"
"$prefix/bin/dxc" --version
echo "built $prefix in $(( $(date +%s) - start )) s"
