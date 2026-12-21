"""Replaces build-machine prefixes in installed text files with a token, and the token with a prefix."""
from __future__ import annotations

import re
from pathlib import Path

TEXT_SUFFIXES = {".cmake", ".pc", ".json", ".txt", ".cfg", ".py", ".sh", ".bat", ".cmd", ".ps1", ".h", ".hpp",
                 ".in", ".yaml", ".yml", ".ini", ".mtlx", ".usda", ".pth", ".la", ".prl", ".targets", ".props"}
SKIP_SUFFIXES = {".pyc", ".pdb", ".so", ".dll", ".lib", ".dylib", ".exe", ".a", ".o", ".obj", ".zip", ".xz", ".gz"}


MAX_TEXT_BYTES = 16 * 1024 * 1024


def is_text(path: Path) -> bool:
    """Any file without NUL bytes in its first 8 KiB and under 16 MiB, whatever its suffix."""
    if path.is_symlink() or path.suffix.lower() in SKIP_SUFFIXES:
        return False
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return False
        head = path.read_bytes()[:8192]
    except OSError:
        return False
    return b"\0" not in head


def _pattern(spelling: str):
    """Drive-letter paths match case-insensitively (CMake may lower-case the letter, Windows ignores case)."""
    flags = re.IGNORECASE if re.match(r"^[A-Za-z]:", spelling) or spelling.startswith("\\\\") else 0
    return re.compile(re.escape(spelling.encode()), flags)


def variants(root: str) -> list[str]:
    """Spellings of one absolute path that can appear in a text file, longest first."""
    root = root.rstrip("/\\")
    forms = {root, root.replace("\\", "/"), root.replace("/", "\\"), root.replace("\\", "\\\\")}
    return sorted(forms, key=len, reverse=True)


def to_token(prefix: Path | str, files: list[str], roots: list[str], token: str,
             subdirs: dict[str, str] | None = None) -> list[str]:
    """Rewrites every spelling of each old root to token; returns the files changed.

    `subdirs` maps a root to the folder of the prefix that takes its place (root -> token/folder).
    Text files are rewritten as bytes (line endings stay).
    """
    prefix = Path(prefix)
    pairs = [(s, token) for r in roots for s in variants(str(r))]
    pairs += [(s, f"{token}/{folder}") for r, folder in (subdirs or {}).items() for s in variants(str(r))]
    pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
    patterns = [(_pattern(s), r.encode()) for s, r in pairs]
    changed = []
    for rel in files:
        path = prefix / rel
        if not is_text(path):
            continue
        data = path.read_bytes()
        new = data
        for pattern, replacement in patterns:
            new = pattern.sub(lambda _m, r=replacement: r, new)
        if new != data:
            path.write_bytes(new)
            changed.append(rel)
    return sorted(changed)


def from_token(prefix: Path | str, files: list[str], token: str, new_prefix: Path | str) -> int:
    """Replaces the token in the listed files with new_prefix (forward slashes, as CMake and pkg-config read them)."""
    prefix = Path(prefix)
    value = str(Path(new_prefix)).replace("\\", "/").encode()
    count = 0
    for rel in files:
        path = prefix / rel
        data = path.read_bytes()
        new = data.replace(token.encode(), value)
        if new != data:
            path.write_bytes(new)
            count += 1
    return count
