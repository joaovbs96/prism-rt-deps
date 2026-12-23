#!/usr/bin/env bash
# Builds the glTF and OBJ OpenUSD file format plugins on macOS (Apple silicon)
# from the source archive pins.json pins (usd_fileformats: repository, commit,
# source_sha512), against the usd-py312 group's OpenUSD, into
#
#   <root>/usd-fileformats-<version>
#
# with plugin/usd/usd{Gltf,Obj}.dylib and their resources, lib/libfileformatUtils.dylib
# and share/licenses/. The packages the plugins add with CPM (usd_fileformats.cpm) are
# downloaded and checked here and handed to CPM as local sources, so the configure
# step downloads nothing. The plugins' own tests run against the installed plugins.
#
# Usage:
#   scripts/macos/build_usd_fileformats_macos.sh --work-dir DIR --root DIR \
#       --usd-stack DIR --image-deps-root DIR --tbb-root DIR --python-root DIR [--jobs N]
# --usd-stack: the usd-py312 group's prefix with osd, mtlx and usd
#   (scripts/macos/build_usd_stack_macos.sh --prefix).
# --image-deps-root: OpenImageIO and zlib (scripts/macos/build_image_deps_macos.sh).
# --python-root: the Python OpenUSD was built with (its Development component).
set -euo pipefail

work="" root="" usd_stack="" image_root="" tbb_root="" python_root="" jobs=""
while [ $# -gt 0 ]; do
    case "$1" in
        --work-dir) work="$2"; shift 2 ;;
        --root) root="$2"; shift 2 ;;
        --usd-stack) usd_stack="$2"; shift 2 ;;
        --image-deps-root) image_root="$2"; shift 2 ;;
        --tbb-root) tbb_root="$2"; shift 2 ;;
        --python-root) python_root="$2"; shift 2 ;;
        --jobs) jobs="$2"; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
fail() { echo "error: $*" >&2; exit 1; }
[ "$(uname)" = "Darwin" ] || fail "build_usd_fileformats_macos.sh builds on macOS"
[ -n "$work" ] && [ -n "$root" ] && [ -n "$usd_stack" ] && [ -n "$image_root" ] && [ -n "$tbb_root" ] &&
    [ -n "$python_root" ] ||
    fail "usage: $0 --work-dir DIR --root DIR --usd-stack DIR --image-deps-root DIR --tbb-root DIR --python-root DIR [--jobs N]"
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
abs() { (cd "$1" && pwd -P); }
work=$(mkdir -p "$work" && abs "$work"); root=$(mkdir -p "$root" && abs "$root")
usd_stack=$(abs "$usd_stack"); image_root=$(abs "$image_root"); tbb_root=$(abs "$tbb_root")
python_root=$(abs "$python_root")
cpus=$(sysctl -n hw.ncpu)
jobs=${jobs:-$(( cpus > 2 ? cpus - 2 : 1 ))}
[ -f "$usd_stack/usd/pxrConfig.cmake" ] || fail "no OpenUSD under $usd_stack/usd"
[ -d "$tbb_root/lib/cmake/TBB" ] || fail "no oneTBB CMake package under $tbb_root"
[ -d "$image_root/lib/cmake/OpenImageIO" ] || fail "no OpenImageIO CMake package under $image_root"
export MACOSX_DEPLOYMENT_TARGET=14.0

# One line per download: what, name, version, url, sha512, licence files (comma separated).
# what: fork, cpm (CPM.cmake), package, test-package.
downloads=$(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
f = json.load(open(sys.argv[1]))["usd_fileformats"]
def url(p):
    if p.get("file"):
        return f"https://github.com/{p['repository']}/releases/download/{p['tag']}/{p['file']}"
    return f"https://github.com/{p['repository']}/archive/{p['commit']}.tar.gz"
print("fork", "usd-fileformats", f["version"], url(f), f["source_sha512"], "-")
c = f["cpm"]["cpm_cmake"]
print("cpm", "CPM", c["version"], url(c), c["sha512"], "-")
for p in f["cpm"]["packages"]:
    what = "test-package" if p.get("tests_only") else "package"
    print(what, p["name"], p["version"], url(p), p["sha512"], ",".join(p.get("licences", [])) or "-")
EOF
)
version=$(awk '$1 == "fork" { print $3 }' <<<"$downloads")
prefix="$root/usd-fileformats-$version"
[ ! -e "$prefix" ] || fail "$prefix exists"

mkdir -p "$work/downloads" "$work/src"
fetch() { # url sha512 -> path of the checked download
    local file="$work/downloads/$(basename "$1")"
    case "$1" in */archive/*) file="$work/downloads/$(basename "$(dirname "$(dirname "$1")")")-$(basename "$1")" ;; esac
    if [ ! -f "$file" ]; then
        curl -fsSL --retry 2 -o "$file.part" "$1"
        mv "$file.part" "$file"
    fi
    echo "$2  $file" | shasum -a 512 -c --status || fail "$file does not match its SHA-512 in pins.json"
    echo "$file"
}
unpack() { # archive dest
    rm -rf "$2" "$2.part"; mkdir -p "$2.part"
    case "$1" in
        *.zip) unzip -q "$1" -d "$2.part" ;;
        *) tar -xzf "$1" -C "$2.part" --strip-components=1 ;;
    esac
    mv "$2.part" "$2"
}

# CPM reads CPM.cmake from the cache when it is there, and each package from
# CPM_<name>_SOURCE; FETCHCONTENT_FULLY_DISCONNECTED stops any update.
cpm_cache="$work/cpm-cache"
cpm_args=(-DCPM_SOURCE_CACHE="$cpm_cache" -DFETCHCONTENT_FULLY_DISCONNECTED=ON)
licence_dirs=()
while read -r what name pkg_version url sha512 licences; do
    archive=$(fetch "$url" "$sha512")
    case "$what" in
        fork) src="$work/src/usd-fileformats"; unpack "$archive" "$src" ;;
        cpm) mkdir -p "$cpm_cache/cpm"; cp "$archive" "$cpm_cache/cpm/CPM_$pkg_version.cmake" ;;
        *)
            unpack "$archive" "$work/src/cpm/$name"
            cpm_args+=(-D"CPM_${name}_SOURCE=$work/src/cpm/$name")
            # share/licenses/usd-fileformats-<name>, as deps_lib/pins.py cpm_package_name names it.
            [ "$what" = test-package ] ||
                licence_dirs+=("$(tr '[:upper:]_' '[:lower:]-' <<<"usd-fileformats-$name"):$work/src/cpm/$name:$licences")
            ;;
    esac
done <<<"$downloads"

# The work tree's and the dependency prefixes' paths in the binaries (__FILE__, debug
# information) as "src" and "deps/<name>", not the build machine's directories.
prefix_map="-ffile-prefix-map=$work=src -ffile-prefix-map=$usd_stack=deps/usd-stack"
prefix_map+=" -ffile-prefix-map=$image_root=deps/image-deps -ffile-prefix-map=$tbb_root=deps/onetbb"
export CFLAGS="$prefix_map${CFLAGS:+ $CFLAGS}"
export CXXFLAGS="$prefix_map${CXXFLAGS:+ $CXXFLAGS}"

echo "== USD file format plugins $version (glTF, OBJ) -> $prefix"
build="$work/build/usd-fileformats"
install="$work/install/usd-fileformats"
rm -rf "$build" "$install"
# The root plugInfo.json is left out: OpenUSD's plugin/usd/plugInfo.json, which
# includes */resources/, is the same file in the merged prefix.
cmake -S "$src" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$install" \
    -DCMAKE_OSX_ARCHITECTURES=arm64 "-DCMAKE_OSX_DEPLOYMENT_TARGET=$MACOSX_DEPLOYMENT_TARGET" \
    -Dpxr_ROOT="$usd_stack/usd" -DPython3_ROOT_DIR="$python_root" \
    "-DCMAKE_PREFIX_PATH=$image_root;$tbb_root;$usd_stack/mtlx;$usd_stack/osd" \
    -DUSD_FILEFORMATS_ENABLE_GLTF=ON -DUSD_FILEFORMATS_ENABLE_OBJ=ON \
    -DUSD_FILEFORMATS_ENABLE_FBX=OFF -DUSD_FILEFORMATS_ENABLE_PLY=OFF -DUSD_FILEFORMATS_ENABLE_STL=OFF \
    -DUSD_FILEFORMATS_ENABLE_SPZ=OFF -DUSD_FILEFORMATS_ENABLE_SBSAR=OFF \
    -DUSD_FILEFORMATS_ENABLE_INSTALL_PLUGINFO_ROOT=OFF -DUSD_FILEFORMATS_BUILD_TESTS=ON \
    "${cpm_args[@]}" \
    > "$work/usd-fileformats.configure.log" 2>&1 || { tail -40 "$work/usd-fileformats.configure.log"; exit 1; }
cmake --build "$build" -j "$jobs" > "$work/usd-fileformats.build.log" 2>&1 ||
    { tail -40 "$work/usd-fileformats.build.log"; exit 1; }
cmake --install "$build" > "$work/usd-fileformats.install.log" 2>&1

# The plugins' tests load the installed plugins through OpenUSD's plugin search path.
PXR_PLUGINPATH_NAME="$install/plugin/usd/usdGltf/resources:$install/plugin/usd/usdObj/resources" \
    ctest --test-dir "$build" -j "$jobs" --output-on-failure --timeout 300 \
    > "$work/usd-fileformats.test.log" 2>&1 || { tail -60 "$work/usd-fileformats.test.log"; exit 1; }
grep -E 'tests passed' "$work/usd-fileformats.test.log"

# Only the plugins and their shared library ship; the install also holds the CPM
# packages' headers, static libraries and CMake files, which are linked in.
mkdir -p "$prefix/plugin/usd" "$prefix/lib"
for plugin in usdGltf usdObj; do
    cp "$install/plugin/usd/lib$plugin.dylib" "$prefix/plugin/usd/"
    cp -R "$install/plugin/usd/$plugin" "$prefix/plugin/usd/"
    # The plugins find libfileformatUtils and the stack's libraries in the merged prefix's lib/.
    install_name_tool -add_rpath @loader_path/../../lib "$prefix/plugin/usd/lib$plugin.dylib"
    codesign --force --sign - "$prefix/plugin/usd/lib$plugin.dylib"
done
cp "$install/lib/libfileformatUtils.dylib" "$prefix/lib/"
mkdir -p "$prefix/share/licenses/usd-fileformats"
cp "$src/LICENSE-2.0.txt" "$prefix/share/licenses/usd-fileformats/"
for entry in "${licence_dirs[@]}"; do
    IFS=: read -r dir from files <<<"$entry"
    mkdir -p "$prefix/share/licenses/$dir"
    for file in ${files//,/ }; do
        cp "$from/$file" "$prefix/share/licenses/$dir/" || fail "no $file in $from"
    done
done

for file in plugin/usd/libusdGltf.dylib plugin/usd/libusdObj.dylib lib/libfileformatUtils.dylib \
    plugin/usd/usdGltf/resources/plugInfo.json plugin/usd/usdObj/resources/plugInfo.json; do
    [ -f "$prefix/$file" ] || fail "$prefix has no $file"
done
echo "built $prefix"
