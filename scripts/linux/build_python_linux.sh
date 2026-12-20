#!/usr/bin/env bash
# Builds the private CPython of the Linux usdview stack: CPython with a shared libpython, which OpenUSD's
# Python bindings link, from the python.org source archive
# pins.json names (python.linux_package.cpython), checked against its
# SHA-256, into a versioned prefix:
#
#   <root>/python-<version>
#
# With --packages, the wheels python.linux_package.wheels pins (PySide6,
# shiboken6, PyOpenGL, NumPy: what usdview and prismrt import) are then
# installed into it, each checked against its SHA-256. They are fetched from
# PyPI by another Python's pip (this one is built without the ssl module), the
# first python3 on PATH, or PRISM_DOWNLOAD_PYTHON.
#
# Optional standard modules whose development files are not installed are not
# built: the package needs ctypes (libffi), bz2, lzma, zlib and uuid, and none
# of readline, curses, dbm, sqlite3, ssl or tkinter. --zlib takes zlib from a
# prefix of its own (the image libraries' one, which the package already
# ships) instead of the system's.
#
#   [PYTHON_SOURCE_ARCHIVE=<archive>] scripts/linux/build_python_linux.sh [--zlib <prefix>] [--packages] <work dir> <root> [jobs]
#     PYTHON_SOURCE_ARCHIVE: a local copy of the source archive (checked
#     against the same SHA-256) instead of the download.
set -euo pipefail

zlib="" packages=0
while [ $# -gt 0 ]; do
    case $1 in
        --zlib) zlib=$2; shift 2 ;;
        --packages) packages=1; shift ;;
        -*) echo "unknown option $1" >&2; exit 2 ;;
        *) break ;;
    esac
done
if [ $# -lt 2 ]; then
    echo "usage: [PYTHON_SOURCE_ARCHIVE=<archive>] $0 [--zlib <prefix>] [--packages] <work dir> <root> [jobs]" >&2
    exit 2
fi
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mkdir -p "$1" && cd "$1" && pwd)
root=$(mkdir -p "$2" && cd "$2" && pwd)
jobs=${3:-$(( $(nproc) > 2 ? $(nproc) - 2 : 1 ))}

read -r series version archive_name sha256 < <(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))["python"]
c = d["linux_package"]["cpython"]
if not (c["version"] + ".").startswith(d["version"] + "."):
    raise SystemExit(f"python.linux_package.cpython {c['version']} is not a {d['version']} release")
print(d["version"], c["version"], c["archive"], c["sha256"])
EOF
)
prefix="$root/python-$version"
[ ! -e "$prefix" ] || { echo "error: $prefix exists" >&2; exit 1; }
if [ -n "$zlib" ]; then
    zlib=$(cd "$zlib" && pwd)
    [ -f "$zlib/include/zlib.h" ] || { echo "error: no zlib in $zlib" >&2; exit 1; }
fi

archive=${PYTHON_SOURCE_ARCHIVE:-$work/downloads/$archive_name}
if [ ! -f "$archive" ]; then
    mkdir -p "$work/downloads"
    curl -fsSL --retry 2 -o "$archive.part" "https://www.python.org/ftp/python/$version/$archive_name"
    mv "$archive.part" "$archive"
fi
echo "$sha256  $archive" | sha256sum -c --status ||
    { echo "error: $archive does not match pins.json's SHA-256" >&2; exit 1; }
src="$work/src/Python-$version"
rm -rf "$src"
mkdir -p "$work/src"
tar -xf "$archive" -C "$work/src"
[ -x "$src/configure" ] || { echo "error: $archive has no Python-$version/configure" >&2; exit 1; }

start=$(date +%s)
echo "== CPython $version -> $prefix"
# The work tree's and the prefixes' paths in the binaries (__FILE__, debug
# information) as "src" and "deps", not the build machine's directories.
cflags="-ffile-prefix-map=$work=src -ffile-prefix-map=$root=deps"
cppflags="" ldflags=""
if [ -n "$zlib" ]; then
    # The zlib module finds this zlib through its run path (the package
    # rewrites run paths relative to the package).
    cppflags="-I$zlib/include" ldflags="-L$zlib/lib -Wl,-rpath,$zlib/lib"
fi
# libffi, bzip2, liblzma and libuuid (pins.json python.linux_package.static_libraries)
# as position-independent static libraries in the work tree, linked into
# _ctypes, _bz2, _lzma and _uuid: the system's copies have different sonames
# on other distributions, so the extension modules must not need them.
static="$work/static"
rm -rf "$static" "$work/static-src"
mkdir -p "$static/include" "$static/lib" "$work/static-src" "$prefix/share/licenses"
while read -r name lib_version url lib_sha256 licences; do
    lib_archive="$work/downloads/$(basename "$url")"
    if [ ! -f "$lib_archive" ]; then
        mkdir -p "$work/downloads"
        curl -fsSL --retry 2 -o "$lib_archive.part" "$url"
        mv "$lib_archive.part" "$lib_archive"
    fi
    echo "$lib_sha256  $lib_archive" | sha256sum -c --status ||
        { echo "error: $lib_archive does not match pins.json's SHA-256" >&2; exit 1; }
    mkdir "$work/static-src/$name"
    tar -xf "$lib_archive" -C "$work/static-src/$name" --strip-components=1
    lib_src="$work/static-src/$name"
    echo "== $name $lib_version (static)"
    lib_cflags="-O2 -fPIC $cflags"
    case $name in
    libffi)
        (cd "$lib_src" && ./configure --prefix="$static" --libdir="$static/lib" --disable-shared --enable-static \
            --with-pic --disable-docs --disable-multi-os-directory CFLAGS="$lib_cflags" &&
         make -j "$jobs" && make install) > "$work/$name.log" 2>&1 ;;
    bzip2)
        (cd "$lib_src" && make -j "$jobs" libbz2.a CFLAGS="$lib_cflags -D_FILE_OFFSET_BITS=64" &&
         cp libbz2.a "$static/lib/" && cp bzlib.h "$static/include/") > "$work/$name.log" 2>&1 ;;
    xz)
        (cd "$lib_src" && ./configure --prefix="$static" --libdir="$static/lib" --disable-shared --enable-static \
            --with-pic --disable-xz --disable-xzdec --disable-lzmadec --disable-lzmainfo --disable-lzma-links \
            --disable-scripts --disable-doc --disable-nls CFLAGS="$lib_cflags" &&
         make -j "$jobs" -C src/liblzma && make -C src/liblzma install) > "$work/$name.log" 2>&1 ;;
    libuuid)
        (cd "$lib_src" && ./configure --prefix="$static" --libdir="$static/lib" --disable-shared --enable-static \
            --with-pic --disable-all-programs --enable-libuuid --disable-nls --without-systemd --without-python \
            --disable-bash-completion --disable-asciidoc --disable-poman CFLAGS="$lib_cflags" &&
         make -j "$jobs" libuuid.la && mkdir -p "$static/include/uuid" && cp libuuid/src/uuid.h "$static/include/uuid/" &&
         cp .libs/libuuid.a "$static/lib/") > "$work/$name.log" 2>&1 ;;
    *) echo "error: no build for $name" >&2; exit 1 ;;
    esac || { tail -40 "$work/$name.log"; exit 1; }
    mkdir -p "$prefix/share/licenses/$name"
    for licence in ${licences//,/ }; do cp "$lib_src/$licence" "$prefix/share/licenses/$name/"; done
done < <(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
for lib in json.load(open(sys.argv[1]))["python"]["linux_package"]["static_libraries"]:
    print(lib["name"], lib["version"], lib["url"], lib["sha256"], ",".join(lib["licences"]))
EOF
)
for a in libffi.a libbz2.a liblzma.a libuuid.a; do [ -f "$static/lib/$a" ] || { echo "error: $static/lib/$a was not built" >&2; exit 1; }; done

# sqlite3 and crypt off: the manylinux image has its own SQLite in /opt/_internal,
# which the module would link through an absolute run path outside the prefix,
# and libcrypt.so.1 is an optional compatibility package on newer systems;
# nothing the stack runs needs either module. No test suite: it is not
# needed at run time, and its fixtures hold Windows paths the leftover scan
# reports.
(cd "$src" && ./configure --prefix="$prefix" --enable-shared --with-ensurepip=install --disable-test-modules \
    CFLAGS="$cflags${CFLAGS:+ $CFLAGS}" CPPFLAGS="$cppflags" LDFLAGS="$ldflags" \
    LIBFFI_CFLAGS="-I$static/include" LIBFFI_LIBS="$static/lib/libffi.a" \
    BZIP2_CFLAGS="-I$static/include" BZIP2_LIBS="$static/lib/libbz2.a" \
    LIBLZMA_CFLAGS="-I$static/include" LIBLZMA_LIBS="$static/lib/liblzma.a" \
    LIBUUID_CFLAGS="-I$static/include/uuid" LIBUUID_LIBS="$static/lib/libuuid.a" \
    py_cv_module__sqlite3=n/a py_cv_module__crypt=n/a) \
    > "$work/python.configure.log" 2>&1 || { tail -40 "$work/python.configure.log"; exit 1; }
make -C "$src" -j "$jobs" > "$work/python.build.log" 2>&1 || { tail -40 "$work/python.build.log"; exit 1; }
make -C "$src" install > "$work/python.install.log" 2>&1 || { tail -40 "$work/python.install.log"; exit 1; }
# The interpreter finds libpython beside itself.
patchelf --set-rpath '$ORIGIN/../lib' "$prefix/bin/python$series"
# The licence and the licences of the software CPython incorporates (expat,
# libmpdec, HACL* and others, Doc/license.rst).
mkdir -p "$prefix/share/licenses/cpython"
cp "$src/LICENSE" "$prefix/share/licenses/cpython/LICENSE"
cp "$src/Doc/license.rst" "$prefix/share/licenses/cpython/license.rst"
# The modules that must build (the build skips a module without its library).
"$prefix/bin/python3" -I -c "import ctypes, bz2, lzma, zlib, _uuid, pyexpat, _decimal" ||
    { echo "error: a standard module the package needs did not build" >&2; grep -A12 -i 'necessary bits' "$work/python.build.log" >&2; exit 1; }
grep -A12 -i -E 'necessary bits|failed to build|missing' "$work/python.build.log" || true
# None of them is needed from the system.
for module in "$prefix/lib/python$series/lib-dynload"/*.so; do
    if readelf -d "$module" | grep -E 'NEEDED.*\[lib(ffi|bz2|lzma|uuid|crypt|sqlite3)\.so' >&2; then
        echo "error: $module links a system library" >&2; exit 1
    fi
done
echo "built $prefix in $(( $(date +%s) - start )) s"

[ $packages = 1 ] || exit 0
# The wheels, each pinned by file name and SHA-256: downloaded by another
# Python's pip, installed offline.
wheels="$work/wheels"
rm -rf "$wheels"
mkdir -p "$wheels"
"$prefix/bin/python3" -I - "$repo/pins.json" "$wheels/requirements.txt" "$wheels/files.txt" <<'EOF'
import json, sys
wheels = json.load(open(sys.argv[1]))["python"]["linux_package"]["wheels"]
with open(sys.argv[2], "w") as requirements, open(sys.argv[3], "w") as files:
    for w in wheels:
        requirements.write(f"{w['name']}=={w['version']} --hash=sha256:{w['sha256']}\n")
        files.write(f"{w['file']}\n")
EOF
"${PRISM_DOWNLOAD_PYTHON:-python3}" -m pip download --disable-pip-version-check --no-cache-dir --no-deps \
    --only-binary=:all: --require-hashes --python-version "$series" -r "$wheels/requirements.txt" -d "$wheels"
while read -r file; do
    [ -f "$wheels/$file" ] || { echo "error: pip did not fetch $file (pins.json)" >&2; exit 1; }
done < "$wheels/files.txt"
"$prefix/bin/python3" -m pip install --disable-pip-version-check --no-cache-dir --no-index --no-deps \
    --require-hashes --only-binary=:all: --find-links "$wheels" -r "$wheels/requirements.txt"
rm -rf "$wheels"
echo "installed the wheels of pins.json into $prefix"
