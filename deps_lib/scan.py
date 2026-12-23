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


# The interpreter's own binaries: the library, the programs and the extension modules.
PYTHON_BINARIES = ["python/*.exe", "python/*.dll", "python/DLLs/*", "bin/python3*", "lib/libpython3*",
                   "lib/python3.*/lib-dynload/*"]
# The libraries a Python build may hold: a text only their code has, and one of their licence.
PYTHON_LIBRARIES = {
    "openssl": (rb"OpenSSL \d+\.\d+\.\d+|SSL_CTX_new", rb"Apache License\s+Version 2\.0"),
    "libffi": (rb"ffi_prep_cif", rb"libffi - Copyright"),
    "bzip2": (rb"bzip2/libbzip2", rb"Julian R? ?Seward"),
    "xz": (rb"liblzma", rb"XZ Utils"),
    "sqlite": (rb"SQLite format 3", rb"SQLite"),
    "zlib": (rb"incorrect header check", rb"Jean-loup Gailly"),
    "expat": (rb"expat_\d", rb"Thai Open Source Software Center"),
    "mpdecimal": (rb"libmpdec", rb"Stefan Krah"),
    "libuuid": (rb"uuid_generate_random", rb"Theodore Ts'o"),
}


def python_licence_problems(prefix: Path | str, files: list[str]) -> list[str]:
    """Libraries inside the prefix's Python without a licence text: one of the library's own in
    share/licenses/<library>/ or among CPython's. An unknown DLL beside the modules counts too."""
    prefix = Path(prefix)
    texts = b"\n".join((prefix / f).read_bytes() for f in files if f.startswith("share/licenses/cpython/"))
    found: dict[str, str] = {}
    problems = []
    for rel in files:
        if not matches(rel, PYTHON_BINARIES) or (prefix / rel).is_symlink():
            continue
        data = (prefix / rel).read_bytes()
        inside = [name for name, (code, _) in PYTHON_LIBRARIES.items() if re.search(code, data)]
        for name in inside:
            found.setdefault(name, rel)
        if not inside and re.fullmatch(r"python/DLLs/[^/]+\.dll", rel):
            problems.append(f"{rel}: a library scan.PYTHON_LIBRARIES does not know")
    for name, rel in sorted(found.items()):
        own = any(f.startswith(f"share/licenses/{name}/") for f in files)
        if not own and not re.search(PYTHON_LIBRARIES[name][1], texts):
            problems.append(f"{rel}: no licence text for {name} in share/licenses/cpython")
    return problems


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
