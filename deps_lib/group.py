"""Turns the component prefixes of one built group into its release archives and asset record."""
from __future__ import annotations

import shutil
from pathlib import Path

from . import archive, elf, manifest, recipes, relocate, scan, stage
from .download import hash_file

SYMBOL_PATTERNS = {"windows-x86_64": ["**/*.pdb"], "linux-x86_64": ["**/*.debug"], "macos-arm64": ["**/*.dSYM/**"]}


class PackagingError(RuntimeError):
    pass


def package_group(pins: dict, platform: str, group: str, components: list[Path], root: Path, work_dirs: list[Path],
                  out_dir: Path, epoch: int, *, strict_licences: bool = False, log=print) -> dict:
    """Stages, rewrites, checks and archives one group. Returns the asset record for the manifest.

    Raises PackagingError with every problem found (forbidden files, layout, build-machine paths,
    licences when strict) instead of writing an archive.
    """
    spec = pins["groups"][group]
    out_dir = Path(out_dir)
    staging = out_dir / f".stage-{platform}-{group}"
    if staging.exists():
        shutil.rmtree(staging)
    files = stage.merge_components(components, staging, exclude=spec.get("exclude"))
    token = pins["prefix_token"]
    roots = [str(c) for c in components] + [str(root)] + [str(w) for w in work_dirs]
    fixups = relocate.to_token(staging, files, roots, token)
    problems: list[str] = []
    if platform.startswith("linux"):
        # every component under the build root, the linked groups' too: all of a profile's groups
        # extract into one prefix
        under_root = [c for c in sorted(Path(root).iterdir()) if c.is_dir()] if Path(root).is_dir() else []
        runpaths, runpath_problems = elf.relative_runpaths(staging, files, [*components, *under_root])
        problems += runpath_problems
        if runpaths:
            log(f"{len(runpaths)} ELF file(s): build-root run path entries rewritten relative to $ORIGIN")
    problems += [f"forbidden: {f}" for f in scan.forbidden_files(files, pins["forbidden"]["paths"])]
    leftovers = scan.find_leftovers(staging, files, roots)
    if leftovers:
        report = out_dir / platform / f"{group}.unrewritten.txt"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("\n".join(leftovers) + "\n", encoding="utf-8", newline="\n")
        problems += leftovers
    binary_hits = scan.find_binary_leftovers(staging, files, roots)
    if binary_hits:
        log(f"warning: {len(binary_hits)} binary file(s) embed a build path, e.g. {binary_hits[0]}")
    problems += archive.check_layout(staging, files, platform.startswith("windows"))
    if platform.startswith("linux"):
        problems += scan.elf_rpath_problems(staging, files)
    if platform.startswith("macos"):
        problems += scan.macho_install_name_problems(staging, files)
    packages = recipes.group_packages(pins, platform, group)
    missing = scan.missing_licences(files, [p["name"] for p in packages])
    if missing:
        message = "no share/licenses folder for: " + ", ".join(missing)
        if strict_licences:
            problems.append(message)
        else:
            log("warning: " + message)
    # symbols go to their own archive, same relative layout
    symbols = [f for f in files if archive.matches(f, SYMBOL_PATTERNS[platform])]
    binaries = [f for f in files if f not in set(symbols)]
    description = manifest.group_description(pins["stack"], platform, group, packages, binaries, fixups,
                                             {"python": pins["python"]["linux_package"]["cpython"]["version"]}
                                             if group == "usd-py312" and platform.startswith("linux") else None)
    description_path = f"share/prismrt-deps/{group}.json"
    (staging / "share" / "prismrt-deps").mkdir(parents=True, exist_ok=True)
    manifest.dump(description, staging / description_path)
    binaries = sorted(binaries + [description_path])
    if problems:
        raise PackagingError(f"{platform}/{group}:\n  " + "\n  ".join(problems))
    name = manifest.archive_name(pins["stack"], platform, group)
    path = archive.make_tar_xz(staging, binaries, out_dir / platform / name, epoch)
    limit = pins["limits"]["max_asset_bytes"]
    if path.stat().st_size > limit:
        raise PackagingError(f"{name} is {path.stat().st_size} bytes, above the {limit} limit")
    record = {
        "file": name, "sha256": hash_file(path), "size": path.stat().st_size,
        "file_count": len(binaries), "file_list_sha256": manifest.file_list_hash(binaries),
        "links": spec["links"], "conflicts": spec["conflicts"],
        "packages": [f"{p['name']} {p['version']}" for p in packages],
        "text_fixups": len(fixups),
        "binary_path_hits": len(binary_hits),
    }
    if symbols:
        sname = manifest.archive_name(pins["stack"], platform, group + "-symbols")
        spath = archive.make_tar_xz(staging, sorted(symbols), out_dir / platform / sname, epoch)
        record["symbols"] = {"file": sname, "sha256": hash_file(spath), "size": spath.stat().st_size}
    (out_dir / platform / f"{group}.asset.json").parent.mkdir(parents=True, exist_ok=True)
    manifest.dump({"group": group, "platform": platform, "record": record, "files": binaries},
                  out_dir / platform / f"{group}.asset.json")
    shutil.rmtree(staging)
    return record
