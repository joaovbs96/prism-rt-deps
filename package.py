#!/usr/bin/env python3
"""Assembles a stack release from the per-platform group archives `build.py build` wrote.

  python package.py release --in DIR --out DIR --commit SHA [--epoch S] [--mirror] [--created TIME]
  python package.py verify  --dir DIR
  python package.py title

`release` reads <in>/<platform>/<group>.asset.json (+ archives), checks the groups of every profile do
not overlap, optionally mirrors the upstream sources and build inputs (hash-checked downloads), and
writes into <out>: every archive, manifest.json, SHA256SUMS and sbom.spdx.json.
`verify` re-hashes the files of a release folder against its manifest and SHA256SUMS, checks that
every library a Linux ELF file needs is in its profile or is a system library; the publish
job runs it on the draft's assets before publishing.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from deps_lib import archive, download, elf, manifest as mf, pins as pinlib, sbom  # noqa: E402


def collect(in_dir: Path, pins: dict) -> tuple[dict, dict]:
    """Returns (platforms for build_manifest, file lists per platform and group)."""
    platforms: dict[str, dict] = {}
    lists: dict[str, dict[str, list[str]]] = {}
    for platform in sorted(pins["platforms"]):
        folder = in_dir / platform
        if not folder.is_dir():
            continue
        assets: dict[str, dict] = {}
        lists[platform] = {}
        for path in sorted(folder.glob("*.asset.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            assets[doc["group"]] = doc["record"]
            lists[platform][doc["group"]] = doc["files"]
        toolchain = {}
        if (folder / "toolchain.json").exists():
            toolchain = json.loads((folder / "toolchain.json").read_text(encoding="utf-8"))
        platforms[platform] = {"toolchain": toolchain, "assets": assets}
    return platforms, lists


def mirror(pins: dict, platforms: dict, out_dir: Path, epoch: int, log=print) -> dict:
    """Downloads the pinned upstream archives of the shipped groups (hash-checked) into the sources /
    build-inputs assets."""
    shipped = {group for info in platforms.values() for group in info["assets"]}
    records: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        buckets: dict[str, list[tuple[str, Path]]] = {"sources": []}
        for s in pinlib.shipped_sources(pins, shipped):
            if s["kind"] == "git":
                continue  # cloned at a commit; see docs/bumping.md
            target = tmp / s["name"] / Path(s["url"].split("?")[0]).name
            download.download(s["url"], target, alg=s["alg"], expected=s["hash"], log=log)
            if s["kind"] == "source":
                buckets["sources"].append((s["name"], target))
            else:
                for platform in s["platforms"]:
                    if platform in platforms:
                        buckets.setdefault(f"build-inputs-{platform}", []).append((s["name"], target))
        for bucket, items in buckets.items():
            name = f"prism-rt-deps-stack-{pins['stack']}-{bucket}.tar.xz"
            path = out_dir / name
            with tarfile.open(path, "w:xz", preset=1) as tar:
                for label, file in sorted(items):
                    info = tar.gettarinfo(file, arcname=f"{label}/{file.name}")
                    info.uid = info.gid = 0; info.uname = info.gname = ""; info.mtime = epoch
                    with open(file, "rb") as f:
                        tar.addfile(info, f)
            if path.stat().st_size > pins["limits"]["max_asset_bytes"]:
                raise SystemExit(f"{name} is above the asset size limit; split the bucket")
            records[bucket] = {"file": name, "sha256": download.hash_file(path), "size": path.stat().st_size,
                               "contents": sorted(label for label, _ in items)}
    return records


def cmd_release(args) -> int:
    pins = pinlib.load_pins()
    errors = pinlib.validate_pins(pins)
    if errors:
        raise SystemExit("pins.json: " + "; ".join(errors))
    in_dir, out_dir = Path(args.in_dir), Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    platforms, lists = collect(in_dir, pins)
    if not platforms:
        raise SystemExit(f"no platform folders under {in_dir}")
    problems: list[str] = []
    for platform, groups in lists.items():
        available, dropped = pinlib.profiles_for(pins, platform)
        for profile, reason in dropped.items():
            print(f"note: profile {profile} is not published for {platform}: {reason}")
        problems += [f"{platform}: {e}" for e in mf.check_disjoint(groups, available)]
        for profile, members in available.items():
            for g in members:
                if g not in groups:
                    problems.append(f"{platform}: group {g} (profile {profile}) was not built")
    if problems:
        raise SystemExit("\n".join(problems))
    extra = {}
    if args.mirror:
        extra = mirror(pins, platforms, out_dir, args.epoch)
    doc = mf.build_manifest(pins, args.commit, platforms)
    if extra:
        doc["mirrors"] = extra
    errors = mf.validate_manifest(doc)
    if errors:
        raise SystemExit("manifest: " + "; ".join(errors))
    records: list[tuple[str, str]] = []
    for platform, info in platforms.items():
        for group, asset in info["assets"].items():
            for entry in (asset, asset.get("symbols")):
                if not entry:
                    continue
                shutil.copy2(in_dir / platform / entry["file"], out_dir / entry["file"])
                records.append((entry["file"], entry["sha256"]))
    for bucket in extra.values():
        records.append((bucket["file"], bucket["sha256"]))
    mf.dump(doc, out_dir / "manifest.json")
    created = args.created or "1970-01-01T00:00:00Z"
    mf.dump(sbom.make_sbom(pins, doc, created), out_dir / "sbom.spdx.json")
    for name in ("manifest.json", "sbom.spdx.json"):
        records.append((name, download.hash_file(out_dir / name)))
    (out_dir / "SHA256SUMS").write_text(mf.sha256sums(records), encoding="utf-8", newline="\n")
    print(f"{len(records)} files in {out_dir}")
    return 0


def cmd_verify(args) -> int:
    folder = Path(args.dir)
    sums = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        sums[name] = digest
    bad = []
    listed = set(sums) | {"SHA256SUMS"}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name not in listed:
            bad.append(f"{path.name}: not listed in SHA256SUMS")
    for name in sums:
        if "/" in name or "\\" in name or name.startswith("."):
            bad.append(f"{name}: not a plain file name")
    for name, digest in sums.items():
        path = folder / name
        if not path.exists():
            bad.append(f"{name}: missing")
        elif download.hash_file(path) != digest:
            bad.append(f"{name}: SHA-256 differs from SHA256SUMS")
    doc = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for platform, info in doc["platforms"].items():
        for group, asset in info["assets"].items():
            for entry in (asset, asset.get("symbols")):
                if entry and sums.get(entry["file"]) != entry["sha256"]:
                    bad.append(f"{entry['file']}: manifest and SHA256SUMS disagree")
    # Linux: every library an ELF file of a profile needs is in that profile's prefix or is a
    # system library (glibc, the GCC runtime, OpenGL/X11), so the prefix runs on any newer system.
    for platform, info in doc["platforms"].items():
        if not platform.startswith("linux"):
            continue
        scanned = {}
        for group, asset in info["assets"].items():
            path = folder / asset["file"]
            if path.exists():
                scanned[group] = elf.archive_elf_needs(path)
        for profile, members in sorted(info.get("profiles", {}).items()):
            groups = {g: scanned[g] for g in members if g in scanned}
            bad += [f"{platform} {profile}: {m}" for m in elf.missing_libraries(groups)]
    for message in bad:
        print(message, file=sys.stderr)
    print("release folder verified" if not bad else f"{len(bad)} problem(s)")
    return 1 if bad else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("release")
    r.add_argument("--in", dest="in_dir", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--commit", required=True)
    r.add_argument("--epoch", type=int, default=int(os.environ.get("SOURCE_DATE_EPOCH", "0")))
    r.add_argument("--created", default="")
    r.add_argument("--mirror", action="store_true", help="download and archive the upstream sources and build inputs")
    v = sub.add_parser("verify"); v.add_argument("--dir", required=True)
    sub.add_parser("title")
    args = parser.parse_args(argv)
    if args.command == "title":
        print(pinlib.release_title(pinlib.load_pins()))
        return 0
    return {"release": cmd_release, "verify": cmd_verify}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
