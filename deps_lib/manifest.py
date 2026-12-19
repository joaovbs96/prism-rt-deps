"""Group descriptions (inside each archive) and the release manifest (one per stack)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

SCHEMA = 1


def file_list_hash(files: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(files)).encode()).hexdigest()


def archive_name(stack: int, platform: str, group: str) -> str:
    return f"prism-rt-deps-stack-{stack}-{platform}-{group}.tar.xz"


def group_description(stack: int, platform: str, group: str, packages: list[dict], files: list[str],
                      text_fixups: list[str], extra: dict | None = None) -> dict:
    """What a group carries about itself under share/prism-rt-deps/<group>.json (no hashes: the
    archive cannot hold its own)."""
    doc = {"schema": SCHEMA, "stack": stack, "platform": platform, "group": group,
           "packages": packages, "text_fixups": sorted(text_fixups), "files": sorted(files)}
    if extra:
        doc.update(extra)
    return doc


def build_manifest(pins: dict, commit: str, platforms: dict[str, dict]) -> dict:
    """platforms: platform -> {"toolchain": {...}, "assets": {group: asset record}} as written by package.py."""
    manifest = {
        "schema": SCHEMA,
        "stack": f"stack-{pins['stack']}",
        "repository": pins["repository"],
        "commit": commit,
        "prefix_token": pins["prefix_token"],
        "platforms": {},
        "packages": package_table(pins),
        "fixups": ["Build-machine prefixes in installed text files (*.cmake, *.pc, *.json, scripts) are replaced by "
                   "the prefix token; fetch_deps.py replaces the token with the extraction prefix."],
    }
    from .pins import profiles_for
    for name, info in sorted(platforms.items()):
        available, _ = profiles_for(pins, name)
        manifest["platforms"][name] = {
            "toolchain": info.get("toolchain", {}),
            "floors": pins["platforms"][name],
            "assets": info["assets"],
            "profiles": available,
            **({"extra": info["extra"]} if info.get("extra") else {}),
        }
    return manifest


def package_table(pins: dict) -> dict:
    from .pins import iter_sources
    table = {}
    for s in iter_sources(pins):
        if s["kind"] == "build-input":
            continue
        table[s["name"]] = {"version": s["version"], "source": s["url"], s["alg"]: s["hash"],
                            "license": pins["licenses"].get(s["name"], "NOASSERTION")}
    return table


def validate_manifest(manifest: dict) -> list[str]:
    errors: list[str] = []
    if manifest.get("schema") != SCHEMA:
        errors.append("schema must be 1")
    for platform, info in manifest.get("platforms", {}).items():
        assets = info.get("assets", {})
        for group, a in assets.items():
            for key in ("file", "sha256", "size", "file_count", "file_list_sha256", "links", "conflicts", "packages"):
                if key not in a:
                    errors.append(f"{platform}/{group}: no {key}")
            for linked in a.get("links", []):
                if linked not in assets:
                    errors.append(f"{platform}/{group}: links {linked}, which the platform lacks")
            for other in a.get("conflicts", []):
                if other in assets and group not in assets[other].get("conflicts", []):
                    errors.append(f"{platform}/{group}: conflict with {other} is not mutual")
        for profile, members in info.get("profiles", {}).items():
            for group in members:
                if group not in assets:
                    errors.append(f"{platform}: profile {profile} names {group}, which has no asset")
    return errors


def check_disjoint(file_lists: dict[str, list[str]], profiles: dict[str, list[str]]) -> list[str]:
    """Within every profile, no file may be in two groups."""
    errors = []
    for profile, members in profiles.items():
        seen: dict[str, str] = {}
        for group in members:
            for f in file_lists.get(group, []):
                if f.startswith("share/prism-rt-deps/"):
                    continue
                if f in seen:
                    errors.append(f"profile {profile}: {f} is in {seen[f]} and {group}")
                seen[f] = group
    return errors


def sha256sums(records: list[tuple[str, str]]) -> str:
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(records))


def dump(doc: dict, path: Path | str) -> None:
    Path(path).write_text(json.dumps(doc, indent=2, sort_keys=False, ensure_ascii=False) + "\n",
                          encoding="utf-8", newline="\n")
