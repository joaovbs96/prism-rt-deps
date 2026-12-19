#!/usr/bin/env python3
"""Prints the commit pins.json pins for a git source, given its repository URL (or section name).

  python3 -I scripts/pin_commit.py https://github.com/PixarAnimationStudios/OpenUSD
"""
import json
import sys
from pathlib import Path

pins = json.loads((Path(__file__).resolve().parent.parent / "pins.json").read_text(encoding="utf-8"))
needle = sys.argv[1].lower().removesuffix(".git").rstrip("/")
for name in ("openusd", "opensubdiv", "materialx", "mdl_sdk", "dxc"):
    section = pins[name]
    if needle == name or needle.endswith("github.com/" + section["repository"].lower()):
        print(section["commit"])
        sys.exit(0)
print(f"no pinned commit for {sys.argv[1]}", file=sys.stderr)
sys.exit(1)
