#!/usr/bin/env bash
# Installs the licence texts that python-build-standalone's archive lacks
# (pins.json python_licences), each checked against its SHA-256:
#
#   <prefix>/share/licenses/cpython/<file>
#
#   scripts/macos/fetch_python_licences_macos.sh <prefix>
set -euo pipefail

[ $# -eq 1 ] || { echo "usage: $0 <prefix>" >&2; exit 2; }
repo=$(cd "$(dirname "$0")/../.." && pwd)
prefix=$1
[ ! -e "$prefix" ] || { echo "error: $prefix exists" >&2; exit 1; }

texts=$(python3 -I - "$repo/pins.json" <<'EOP'
import json, sys
for text in json.load(open(sys.argv[1]))["python_licences"]["files"]:
    print(text["file"], text["url"], text["sha256"])
EOP
)
rm -rf "$prefix.part"
mkdir -p "$prefix.part/share/licenses/cpython"
while read -r file url sha256; do
    target="$prefix.part/share/licenses/cpython/$file"
    curl -fsSL --retry 3 -o "$target" "$url"
    echo "$sha256  $target" | shasum -a 256 -c --status ||
        { echo "error: $url does not match its SHA-256 in pins.json" >&2; exit 1; }
done <<< "$texts"
mv "$prefix.part" "$prefix"
echo "installed $prefix"
