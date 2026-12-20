#!/usr/bin/env bash
# Installs the relocatable CPython of the macOS package (the usdview package
# --python) from python-build-standalone's install_only archive that
# pins.json names (python.macos_package), checked against its SHA-256,
# into a versioned prefix:
#
#   <root>/python-<version>/bin/python3
#
# Its minor version must be pins.json's python.version: OpenUSD's
# Python modules and usdview are built against it.
#
#   scripts/macos/fetch_python_macos.sh <work dir> <root>
set -euo pipefail

if [ $# -lt 2 ]; then
    echo "usage: $0 <work dir> <root>" >&2
    exit 2
fi
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mkdir -p "$1" && cd "$1" && pwd)
root=$(mkdir -p "$2" && cd "$2" && pwd)

read -r minor version release archive_name sha256 < <(python3 -I - "$repo/pins.json" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))["python"]
m = d["macos_package"]
print(d["version"], m["cpython"], m["release"], m["archive"], m["sha256"])
EOF
)
case $version in
"$minor".*) ;;
*) echo "error: python.macos_package is CPython $version, python.version is $minor" >&2; exit 1 ;;
esac
prefix="$root/python-$version"
[ ! -e "$prefix" ] || { echo "error: $prefix exists" >&2; exit 1; }

archive="$work/downloads/$archive_name"
mkdir -p "$work/downloads"
if [ ! -f "$archive" ]; then
    curl -fsSL --retry 2 -o "$archive.part" \
        "https://github.com/astral-sh/python-build-standalone/releases/download/$release/${archive_name//+/%2B}"
    mv "$archive.part" "$archive"
fi
echo "$sha256  $archive" | shasum -a 256 -c --status ||
    { echo "error: $archive does not match its SHA-256 in pins.json" >&2; exit 1; }
# The archive holds one directory, python/.
rm -rf "$prefix.part"
mkdir -p "$prefix.part"
tar -xzf "$archive" -C "$prefix.part" --strip-components=1
# Tcl/Tk and what uses it (tkinter, IDLE, turtle): OpenUSD and usdview do not
# use them (usdview is Qt), and the archive's Tcl extension libraries have
# bare install names the packager refuses.
part="$prefix.part"
rm -rf "$part"/lib/libtcl*.dylib "$part"/lib/libtk*.dylib "$part"/lib/tcl[0-9]* "$part"/lib/tk[0-9]* \
    "$part"/lib/itcl[0-9]* "$part"/lib/thread[0-9]* "$part"/bin/idle3* \
    "$part/lib/python$minor/tkinter" "$part/lib/python$minor/idlelib" "$part/lib/python$minor/turtledemo" \
    "$part/lib/python$minor/turtle.py" "$part/lib/python$minor"/lib-dynload/_tkinter.*.so
# The licence (with those of the software CPython incorporates) in
# share/licenses/cpython/, where the packager collects it.
mkdir -p "$prefix.part/share/licenses/cpython"
cp "$prefix.part/lib/python$minor/LICENSE.txt" "$prefix.part/share/licenses/cpython/LICENSE.txt"
mv "$prefix.part" "$prefix"
"$prefix/bin/python3" -c "import sys; assert sys.version.startswith('$version'), sys.version"
! "$prefix/bin/python3" -I -c "import _tkinter" 2>/dev/null || { echo "error: $prefix still has Tcl/Tk" >&2; exit 1; }
echo "installed $prefix"
