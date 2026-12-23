"""Merges the component prefixes a group's build scripts produced into one staging prefix."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .archive import matches


def merge_components(components: list[Path | str], staging: Path | str, exclude: list[str] | None = None) -> list[str]:
    """Copies each component's tree into staging, keeping symlinks; any file present twice is an error.

    Returns the prefix-relative paths added (excluded paths are skipped).
    """
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    added: list[str] = []
    for component in map(Path, components):
        for dirpath, dirnames, filenames in os.walk(component):
            dirnames.sort()
            base = Path(dirpath).relative_to(component)
            for name in dirnames:
                if (Path(dirpath) / name).is_symlink():
                    filenames.append(name)
            for name in sorted(filenames):
                rel = (base / name).as_posix()
                if exclude and matches(rel, exclude):
                    continue
                src, dst = Path(dirpath) / name, staging / rel
                if dst.exists() or dst.is_symlink():
                    raise FileExistsError(f"{rel} exists in two components ({component})")
                dst.parent.mkdir(parents=True, exist_ok=True)
                if src.is_symlink():
                    os.symlink(os.readlink(src), dst)
                else:
                    shutil.copy2(src, dst)
                added.append(rel)
    return sorted(added)


def copy_file(staging: Path | str, source: str, target: str) -> str:
    """Copies one staged file to a second prefix-relative path, which must be free."""
    src, dst = Path(staging) / source, Path(staging) / target
    if dst.exists():
        raise FileExistsError(f"{target} exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return target
