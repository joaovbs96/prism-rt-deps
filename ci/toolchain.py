#!/usr/bin/env python3
"""Writes toolchain.json: the compiler, SDK, CMake and runner image versions a platform's jobs ran with.

  python ci/toolchain.py <platform> <output file>
"""
import json
import os
import platform as platform_module
import re
import shutil
import subprocess
import sys


def first_line(argv, pattern=None):
    exe = shutil.which(argv[0])
    if not exe:
        return None
    result = subprocess.run([exe, *argv[1:]], capture_output=True, text=True)
    text = (result.stdout + result.stderr).strip()
    if pattern:
        m = re.search(pattern, text)
        return m.group(1) if m else text.splitlines()[0] if text else None
    return text.splitlines()[0] if text else None


def main() -> int:
    plat, out = sys.argv[1], sys.argv[2]
    info = {"runner_image": " ".join(filter(None, [os.environ.get("ImageOS"), os.environ.get("ImageVersion")])) or None,
            "os": platform_module.platform(),
            "cmake": first_line(["cmake", "--version"], r"version ([\d.]+)"),
            "ninja": first_line(["ninja", "--version"]),
            "python": platform_module.python_version()}
    if plat.startswith("windows"):
        info["msvc"] = first_line(["cl"], r"Version ([\d.]+)")
    elif plat.startswith("linux"):
        info["gcc"] = first_line(["gcc", "--version"])
        info["glibc"] = first_line(["ldd", "--version"])
    else:
        info["xcode"] = first_line(["xcodebuild", "-version"])
        info["clang"] = first_line(["clang", "--version"])
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump({k: v for k, v in info.items() if v}, f, indent=2)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
