"""Deterministic .tar.xz archives of a staged prefix, and their safe extraction."""
from __future__ import annotations

import fnmatch
import os
import re
import stat
import tarfile
from pathlib import Path, PurePosixPath


def _glob_to_re(pattern: str) -> re.Pattern:
    """`**` matches across directories, `*` and `?` do not."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"; i += 3; continue
        if pattern.startswith("**", i):
            out += ".*"; i += 2; continue
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        else:
            out += re.escape(c)
        i += 1
    return re.compile("^" + out + "$")


def matches(path: str, patterns: list[str]) -> bool:
    return any(_glob_to_re(p).match(path) for p in patterns)


def list_files(prefix: Path | str, exclude: list[str] | None = None) -> list[str]:
    """Sorted prefix-relative POSIX paths of files and symlinks (not directories)."""
    prefix = Path(prefix)
    files = []
    for dirpath, dirnames, filenames in os.walk(prefix):
        dirnames.sort()
        for name in sorted(filenames + [d for d in dirnames if (Path(dirpath) / d).is_symlink()]):
            rel = (Path(dirpath) / name).relative_to(prefix).as_posix()
            if exclude and matches(rel, exclude):
                continue
            files.append(rel)
    return sorted(files)


def check_layout(prefix: Path | str, files: list[str], windows: bool) -> list[str]:
    """Problems that make an archive unusable on its platform."""
    problems = []
    folded: dict[str, str] = {}
    for rel in files:
        key = rel.lower()
        if key in folded and folded[key] != rel:
            problems.append(f"names differ only in case: {folded[key]} and {rel}")
        folded[key] = rel
        if windows and (Path(prefix) / rel).is_symlink():
            problems.append(f"symbolic link in a Windows archive: {rel}")
        if re.search(r'[<>:"|?*]', rel):
            problems.append(f"character not allowed on Windows: {rel}")
    return problems


def make_tar_xz(prefix: Path | str, files: list[str], out: Path | str, epoch: int) -> Path:
    """Writes files (relative to prefix) as a tar.xz with sorted members and fixed owner and time."""
    prefix, out = Path(prefix), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    def normalise(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = epoch
        if not info.issym():
            info.mode = 0o755 if (info.mode & 0o111) else 0o644
        return info

    with tarfile.open(out, "w:xz", format=tarfile.PAX_FORMAT, preset=6) as tar:
        for rel in sorted(files):
            tar.add(prefix / rel, arcname=rel, recursive=False, filter=normalise)
    return out


def extract_tar_xz(archive: Path | str, dest: Path | str, *, forbid_overwrite_in: set[str] | None = None) -> list[str]:
    """Extracts into dest with tarfile's `data` filter; returns the member names.

    A member whose name is in forbid_overwrite_in (files of groups already extracted) is an error.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    with tarfile.open(archive, "r:xz") as tar:
        members = tar.getmembers()
        for member in members:
            names.append(member.name)
            if forbid_overwrite_in and member.name in forbid_overwrite_in:
                raise FileExistsError(f"{archive}: {member.name} is already in the prefix (groups overlap)")
        tar.extractall(dest, members=members, filter="data")
    return names
