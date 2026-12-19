"""Checks of a staged or extracted prefix: leftovers of the build machine, forbidden files, licences."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .archive import matches
from .relocate import _pattern, is_text, variants


def forbidden_files(files: list[str], patterns: list[str]) -> list[str]:
    lowered = [p.lower() for p in patterns]
    return [f for f in files if matches(f.lower(), lowered)]


def find_leftovers(prefix: Path | str, files: list[str], needles: list[str], allow: list[str] | None = None) -> list[str]:
    """Text files that still contain a build-machine path. `allow` globs list files that cannot be loaded
    (documentation, generated sources) and are reported by the caller instead of failing."""
    prefix = Path(prefix)
    hits = []
    needles = [v for n in needles for v in variants(n)]
    for rel in files:
        if allow and matches(rel, allow):
            continue
        path = prefix / rel
        if not is_text(path):
            continue
        data = path.read_bytes()
        for needle in needles:
            if _pattern(needle).search(data):
                hits.append(f"{rel}: contains {needle}")
                break
    return hits


def find_binary_leftovers(prefix: Path | str, files: list[str], needles: list[str]) -> list[str]:
    """Binary files that embed a build-machine path (__FILE__, debug paths). These cannot be rewritten;
    they are reported, not failed."""
    prefix = Path(prefix)
    patterns = [_pattern(v) for n in needles for v in variants(n)]
    hits = []
    for rel in files:
        path = prefix / rel
        if path.is_symlink() or is_text(path):
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if any(p.search(data) for p in patterns):
            hits.append(rel)
    return hits


def missing_licences(files: list[str], packages: list[str]) -> list[str]:
    """Packages without a share/licenses/<name>/ folder holding at least one file."""
    have = set()
    for f in files:
        m = re.match(r"share/licenses/([^/]+)/.+", f)
        if m:
            have.add(m.group(1).lower())
    return [p for p in packages if p.lower() not in have]


def elf_rpath_problems(prefix: Path | str, files: list[str]) -> list[str]:
    """RUNPATH/RPATH entries of ELF files that are not $ORIGIN based (needs readelf; skipped without it)."""
    readelf = shutil.which("readelf")
    if not readelf:
        return []
    problems = []
    for rel in files:
        path = Path(prefix) / rel
        if path.is_symlink() or not (rel.endswith(".so") or ".so." in rel):
            continue
        out = subprocess.run([readelf, "-d", str(path)], capture_output=True, text=True).stdout
        for m in re.finditer(r"\((?:RUNPATH|RPATH)\).*\[(.*)\]", out):
            for entry in m.group(1).split(":"):
                if entry and not entry.startswith("$ORIGIN"):
                    problems.append(f"{rel}: RPATH entry {entry}")
    return problems


def macho_install_name_problems(prefix: Path | str, files: list[str]) -> list[str]:
    """Install names and rpaths that are not @rpath/@loader_path based (needs otool; skipped without it)."""
    otool = shutil.which("otool")
    if not otool:
        return []
    problems = []
    for rel in files:
        path = Path(prefix) / rel
        if path.is_symlink() or not rel.endswith(".dylib"):
            continue
        out = subprocess.run([otool, "-L", str(path)], capture_output=True, text=True).stdout.splitlines()[1:]
        for line in out:
            name = line.strip().split(" ")[0]
            if name and not name.startswith(("@rpath/", "@loader_path/", "/usr/lib/", "/System/")):
                problems.append(f"{rel}: load command {name}")
    return problems
