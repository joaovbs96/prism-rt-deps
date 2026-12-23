"""Run paths of staged ELF files: build-root entries become $ORIGIN-relative ones.

The Linux build scripts install each component into a prefix of its own under the build root, and
some upstream projects write that prefix (or the prefix of a library they link) into the run path of
what they install, whatever CMAKE_INSTALL_RPATH says. Every component of a group is merged into one
prefix, so an entry `<component>/<dir>` names `<prefix>/<dir>` after the merge: it is rewritten,
relative to the file's own folder, as `$ORIGIN/<path>`. Entries already based on $ORIGIN stay; any
other absolute entry is left for the packager's check to report. Only the staged copies change, so
the build root keeps working for the groups built after it.

The second half reads DT_NEEDED from the ELF members of the release archives (no extraction, no
readelf) and lists the libraries a profile needs that neither its prefix nor the system provides.
"""
from __future__ import annotations

import posixpath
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
                relative = posixpath.relpath(target.as_posix(), folder.as_posix())
                new = "$ORIGIN" if relative == "." else f"$ORIGIN/{relative}"
                break
        if new not in out:
            out.append(new)
    return out


def relative_runpaths(prefix: Path | str, files: list[str], components: list[Path | str]) -> tuple[list[str], list[str]]:
    """Rewrites the run paths of the ELF files among `files` (prefix-relative). Returns (changed files,
    problems). Needs readelf when there are ELF files, and patchelf when an entry must change; their
    absence is then a problem."""
    prefix = Path(prefix)
    elf_files = [rel for rel in files if is_elf(prefix / rel)]
    if not elf_files:
        return [], []
    readelf, patchelf = shutil.which("readelf"), shutil.which("patchelf")
    if not readelf:
        return [], ["readelf not found: the run paths of the ELF files were not checked"]
    roots = [str(Path(c)) for c in components]
    changed, problems = [], []
    for rel in elf_files:
        path = prefix / rel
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


# Libraries a Linux prefix may need from the system: glibc, the GCC runtime, and the OpenGL/X11
# libraries of OpenUSD's imaging and usdview (provided by the display stack, never shipped).
SYSTEM_LIBRARIES = re.compile(
    r"^(libc\.so\.6|libm\.so\.6|libdl\.so\.2|libpthread\.so\.0|librt\.so\.1|libutil\.so\.1|libresolv\.so\.2|"
    r"ld-linux-x86-64\.so\.2|libstdc\+\+\.so\.6|libgcc_s\.so\.1|"
    r"libGL\.so\.1|libOpenGL\.so\.0|libGLX\.so\.0|libEGL\.so\.1|libGLU\.so\.1|"
    r"libX11\.so\.6|libX11-xcb\.so\.1|libXext\.so\.6|libXt\.so\.6|libXi\.so\.6|libXrender\.so\.1|libXrandr\.so\.2|"
    r"libXfixes\.so\.3|libXcursor\.so\.1|libXinerama\.so\.1|libXxf86vm\.so\.1|libXau\.so\.6|libXdmcp\.so\.6|"
    r"libICE\.so\.6|libSM\.so\.6|libxcb[-a-z0-9]*\.so\.[0-9]+)$")


def needed_from_bytes(data: bytes) -> list[str] | None:
    """DT_NEEDED entries of a 64-bit little-endian ELF image, or None when `data` is not one.

    Reads the program headers only (PT_DYNAMIC and the PT_LOAD segments that map DT_STRTAB),
    like the dynamic loader does, so stripped files work."""
    import struct
    if len(data) < 64 or data[:4] != ELF_MAGIC or data[4] != 2 or data[5] != 1:
        return None
    phoff, = struct.unpack_from("<Q", data, 0x20)
    phentsize, phnum = struct.unpack_from("<HH", data, 0x36)
    loads, dynamic = [], None
    for i in range(phnum):
        off = phoff + i * phentsize
        if off + 56 > len(data):
            return None
        p_type, _flags, p_offset, p_vaddr, _paddr, p_filesz = struct.unpack_from("<IIQQQQ", data, off)
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dynamic = (p_offset, p_filesz)
    if dynamic is None:
        return []
    needed_offsets, strtab = [], None
    off, end = dynamic[0], dynamic[0] + dynamic[1]
    while off + 16 <= min(end, len(data)):
        tag, value = struct.unpack_from("<qQ", data, off)
        off += 16
        if tag == 0:
            break
        if tag == 1:
            needed_offsets.append(value)
        elif tag == 5:
            strtab = value
    if strtab is None:
        return [] if not needed_offsets else None
    for vaddr, offset, size in loads:
        if vaddr <= strtab < vaddr + size:
            base = strtab - vaddr + offset
            break
    else:
        return None
    names = []
    for value in needed_offsets:
        start = base + value
        stop = data.find(b"\0", start)
        if stop < 0:
            return None
        names.append(data[start:stop].decode("utf-8", "replace"))
    return names


def archive_elf_needs(archive: Path | str) -> tuple[set[str], dict[str, list[str]]]:
    """(file names in the archive, {member: DT_NEEDED} for its ELF members), read as a stream."""
    import tarfile
    names: set[str] = set()
    needs: dict[str, list[str]] = {}
    with tarfile.open(archive, "r|*") as tar:
        for member in tar:
            if member.isfile() or member.issym():
                names.add(PurePosixPath(member.name).name)
            if not member.isfile():
                continue
            f = tar.extractfile(member)
            if f is None or f.read(4) != ELF_MAGIC:
                continue
            data = ELF_MAGIC + f.read()
            needed = needed_from_bytes(data)
            if needed:
                needs[member.name] = needed
    return names, needs


def missing_libraries(groups: dict[str, tuple[set[str], dict[str, list[str]]]]) -> list[str]:
    """The DT_NEEDED entries of a profile's ELF files that neither its own files nor the system
    allowlist provide; `groups` maps each group of the profile to archive_elf_needs()."""
    present = set().union(*(names for names, _ in groups.values())) if groups else set()
    problems = []
    for group, (_, needs) in sorted(groups.items()):
        for member, needed in sorted(needs.items()):
            for lib in needed:
                if lib not in present and not SYSTEM_LIBRARIES.match(lib):
                    problems.append(f"{group}: {member} needs {lib}, which is neither in the prefix nor a system library")
    return problems
