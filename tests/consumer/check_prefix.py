#!/usr/bin/env python3
"""Checks an extracted prefix: the prefix token is gone, no build-machine path is left in text files,
no forbidden component is present, load paths are relocatable (readelf/otool when available), every library
inside the Python has its licence text.

  python tests/consumer/check_prefix.py <prefix>

Exit code 1 lists the problems.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deps_lib import archive, pins as pinlib, scan  # noqa: E402

# The workspace of the build jobs, not the runner's home or work folder: the prefix under test is extracted
# below those, so its own path legitimately appears in files that record the install location.
BUILD_MACHINE_MARKERS = ["/__w/prism-rt-deps/", "/Users/runner/work/prism-rt-deps/", "/home/runner/work/prism-rt-deps/",
                         "D:/a/prism-rt-deps/", "D:\\a\\prism-rt-deps\\", "/hostedtoolcache/", "/github/workspace",
                         "/tmp/prism"]


def main() -> int:
    prefix = Path(sys.argv[1]).resolve()
    pins = pinlib.load_pins()
    token = pins["prefix_token"]
    files = archive.list_files(prefix)
    problems = []
    descriptions = sorted((prefix / "share" / "prism-rt-deps").glob("*.json"))
    groups = [p for p in descriptions if p.name != "manifest.json"]
    if not groups:
        problems.append("no group descriptions under share/prism-rt-deps")
    for path in groups:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for rel in doc["text_fixups"]:
            if token.encode() in (prefix / rel).read_bytes():
                problems.append(f"{rel}: prefix token not replaced")
    problems += scan.find_leftovers(prefix, files, BUILD_MACHINE_MARKERS, allow=["share/doc/**", "**/*.html"])
    problems += scan.forbidden_files(files, pins["forbidden"]["paths"])
    problems += scan.elf_rpath_problems(prefix, files)
    problems += scan.macho_install_name_problems(prefix, files)
    problems += scan.python_licence_problems(prefix, files)
    for message in problems:
        print(message, file=sys.stderr)
    print(f"{prefix}: {len(files)} files, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
