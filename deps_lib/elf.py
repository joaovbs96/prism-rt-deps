"""Run paths of staged ELF files: build-root entries become $ORIGIN-relative ones.

The Linux build scripts install each component into a prefix of its own under the build root, and
some upstream projects write that prefix (or the prefix of a library they link) into the run path of
what they install, whatever CMAKE_INSTALL_RPATH says. Every component of a group is merged into one
prefix, so an entry `<component>/<dir>` names `<prefix>/<dir>` after the merge: it is rewritten,
relative to the file's own folder, as `$ORIGIN/<path>`. Entries already based on $ORIGIN stay; any
other absolute entry is left for the packager's check to report. Only the staged copies change, so
the build root keeps working for the groups built after it.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path, PurePosixPath

ELF_MAGIC = b"\x7fELF"


def is_elf(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with open(path, "rb") as f:
        return f.read(4) == ELF_MAGIC


def read_runpath(path: Path, readelf: str) -> tuple[str, list[str]] | None:
    """(tag, entries) of the file's DT_RUNPATH or DT_RPATH, or None when it has neither."""
    out = subprocess.run([readelf, "-d", str(path)], capture_output=True, text=True).stdout
    m = re.search(r"\((RUNPATH|RPATH)\).*\[(.*)\]", out)
    if not m:
        return None
    return m.group(1), [e for e in m.group(2).split(":") if e]


def rewrite_entries(rel: str, entries: list[str], components: list[str]) -> list[str]:
    """The new entries of the file at prefix-relative `rel`: build-root entries as $ORIGIN paths,
    the others unchanged, duplicates removed in order."""
    folder = PurePosixPath(rel).parent
    roots = sorted((c.rstrip("/") for c in components), key=len, reverse=True)
    out: list[str] = []
    for entry in entries:
        new = entry
        for root in roots:
            if entry == root or entry.startswith(root + "/"):
                target = PurePosixPath(entry[len(root):].lstrip("/") or ".")
                relative = os.path.relpath(target.as_posix(), folder.as_posix())
                new = "$ORIGIN" if relative == "." else f"$ORIGIN/{relative}"
                break
        if new not in out:
            out.append(new)
    return out


def relative_runpaths(prefix: Path | str, files: list[str], components: list[Path | str]) -> tuple[list[str], list[str]]:
    """Rewrites the run paths of the ELF files among `files` (prefix-relative). Returns (changed files,
    problems). Needs readelf and patchelf; their absence is a problem when an entry must change."""
    prefix = Path(prefix)
    readelf, patchelf = shutil.which("readelf"), shutil.which("patchelf")
    if not readelf:
        return [], ["readelf not found: the run paths of the ELF files were not checked"]
    roots = [str(Path(c)) for c in components]
    changed, problems = [], []
    for rel in files:
        path = prefix / rel
        if not is_elf(path):
            continue
        current = read_runpath(path, readelf)
        if current is None:
            continue
        tag, entries = current
        new = rewrite_entries(rel, entries, roots)
        if new == entries:
            continue
        if not patchelf:
            problems.append(f"patchelf not found: cannot rewrite the run path of {rel}")
            continue
        mode = path.stat().st_mode
        if not mode & stat.S_IWUSR:
            path.chmod(mode | stat.S_IWUSR)
        # The tag stays: DT_RPATH also applies to the libraries a library loads, DT_RUNPATH does not.
        argv = [patchelf, "--set-rpath", ":".join(new), str(path)]
        if tag == "RPATH":
            argv.insert(1, "--force-rpath")
        result = subprocess.run(argv, capture_output=True, text=True)
        path.chmod(mode)
        if result.returncode != 0:
            problems.append(f"{rel}: patchelf failed: {result.stderr.strip()}")
            continue
        changed.append(rel)
    return sorted(changed), problems
