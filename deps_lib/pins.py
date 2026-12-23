"""Reads and checks pins.json, and lists the upstream sources it names."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEX = {"sha256": 64, "sha512": 128}


def load_pins(path: Path | str | None = None) -> dict:
    path = Path(path) if path else ROOT / "pins.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _hex_ok(value: str, alg: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]{%d}" % HEX[alg], value or ""))


def validate_pins(pins: dict) -> list[str]:
    """Returns the problems found (empty when the pins are consistent)."""
    errors: list[str] = []
    if pins.get("schema") != 1:
        errors.append("schema must be 1")
    if not isinstance(pins.get("stack"), int) or pins["stack"] < 1:
        errors.append("stack must be a positive integer")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", pins.get("repository", "")):
        errors.append("repository must be <owner>/<name>")
    for name, alg, section, key in [
        ("onetbb.windows_sha512", "sha512", "onetbb", "windows_sha512"),
        ("onetbb.source_sha512", "sha512", "onetbb", "source_sha512"),
        ("embree.windows_sha512", "sha512", "embree", "windows_sha512"),
        ("embree.source_sha512", "sha512", "embree", "source_sha512"),
        ("oidn.source_sha256", "sha256", "oidn", "source_sha256"),
        ("oidn.ispc_sha256", "sha256", "oidn", "ispc_sha256"),
        ("oidn.ispc_macos_sha256", "sha256", "oidn", "ispc_macos_sha256"),
        ("oidn.ispc_linux_sha256", "sha256", "oidn", "ispc_linux_sha256"),
        ("spirv_cross.source_sha512", "sha512", "spirv_cross", "source_sha512"),
        ("openvdb.source_sha512", "sha512", "openvdb", "source_sha512"),
        ("openusd.source_sha512", "sha512", "openusd", "source_sha512"),
        ("opensubdiv.source_sha512", "sha512", "opensubdiv", "source_sha512"),
        ("materialx.source_sha512", "sha512", "materialx", "source_sha512"),
        ("mdl_sdk.clang_linux.sha512", "sha512", "mdl_sdk", None),
    ]:
        if section == "mdl_sdk":
            value = pins.get("mdl_sdk", {}).get("clang_linux", {}).get("sha512", "")
        else:
            value = pins.get(section, {}).get(key, "")
        if not _hex_ok(value, alg):
            errors.append(f"{name} is not {HEX[alg]} hex digits")
    for key in ("sha512", "sha512_zip"):
        if not _hex_ok(pins.get("mdl_sdk", {}).get("boost", {}).get(key, ""), "sha512"):
            errors.append(f"mdl_sdk.boost.{key} is not 128 hex digits")
    if not _hex_ok(pins.get("mdl_sdk", {}).get("clang_macos", {}).get("sha256", ""), "sha256"):
        errors.append("mdl_sdk.clang_macos.sha256 is not 64 hex digits")
    for key in ("openusd", "opensubdiv", "materialx", "mdl_sdk", "dxc", "usd_fileformats", "openvdb"):
        if not re.fullmatch(r"[0-9a-f]{40}", pins.get(key, {}).get("commit", "")):
            errors.append(f"{key}.commit is not a 40 digit commit")
    fileformats = pins.get("usd_fileformats", {})
    if not _hex_ok(fileformats.get("source_sha512", ""), "sha512"):
        errors.append("usd_fileformats.source_sha512 is not 128 hex digits")
    cpm = fileformats.get("cpm", {})
    for entry in [{"name": "cpm_cmake", **cpm.get("cpm_cmake", {})}, *cpm.get("packages", [])]:
        name = entry.get("name", "?")
        if not re.fullmatch(r"[0-9a-f]{40}", entry.get("commit", "")):
            errors.append(f"usd_fileformats cpm {name}: commit is not a 40 digit commit")
        if not _hex_ok(entry.get("sha512", ""), "sha512"):
            errors.append(f"usd_fileformats cpm {name}: sha512 is not 128 hex digits")
        if entry.get("file") and not entry.get("tag"):
            errors.append(f"usd_fileformats cpm {name}: a release file needs its tag")
    seen = set()
    for package in pins.get("image_deps", {}).get("packages", []):
        name = package.get("name", "?")
        for key in ("name", "version", "repository", "ref", "sha512"):
            if not package.get(key):
                errors.append(f"image_deps package {name} has no {key}")
        if not _hex_ok(package.get("sha512", ""), "sha512"):
            errors.append(f"image_deps package {name}: sha512 is not 128 hex digits")
        if name in seen:
            errors.append(f"image_deps package {name} listed twice")
        seen.add(name)
    cpython = pins.get("python", {}).get("linux_package", {}).get("cpython", {})
    if not _hex_ok(cpython.get("sha256", ""), "sha256"):
        errors.append("python.linux_package.cpython.sha256 is not 64 hex digits")
    for package in ("macos_package", "windows_package"):
        if not _hex_ok(pins.get("python", {}).get(package, {}).get("sha256", ""), "sha256"):
            errors.append(f"python.{package}.sha256 is not 64 hex digits")
    for text in pins.get("python_licences", {}).get("files", []):
        name = text.get("file", "?")
        if not _hex_ok(text.get("sha256", ""), "sha256"):
            errors.append(f"python_licences {name}: sha256 is not 64 hex digits")
        for package in ("macos_package", "windows_package"):
            spec = pins.get("python", {}).get(package, {})
            tags = (f"/v{spec.get('cpython')}/", f"/{spec.get('release')}/")
            if not any(tag in text.get("url", "") for tag in tags):
                errors.append(f"python_licences {name}: the url names neither tag of python.{package}")
    for wheel in pins.get("python", {}).get("linux_package", {}).get("wheels", []):
        if not _hex_ok(wheel.get("sha256", ""), "sha256"):
            errors.append(f"python wheel {wheel.get('name')}: sha256 is not 64 hex digits")
    groups = pins.get("groups", {})
    for group, spec in groups.items():
        for field in ("links", "conflicts"):
            for other in spec.get(field, []):
                if other not in groups:
                    errors.append(f"group {group}: {field} names unknown group {other}")
    for profile, members in pins.get("profiles", {}).items():
        for group in members:
            if group not in groups:
                errors.append(f"profile {profile}: unknown group {group}")
        for group in members:
            for linked in groups.get(group, {}).get("links", []):
                if linked not in members:
                    errors.append(f"profile {profile}: {group} links {linked}, which the profile lacks")
            for other in groups.get(group, {}).get("conflicts", []):
                if other in members:
                    errors.append(f"profile {profile}: {group} conflicts with {other}")
    for platform, info in pins.get("platforms", {}).items():
        if platform.startswith("_"):
            continue
        for g in info.get("unavailable_groups", []):
            if g not in groups:
                errors.append(f"platform {platform}: unavailable group {g} is unknown")
    if not pins.get("prefix_token"):
        errors.append("prefix_token is missing")
    return errors


def profiles_for(pins: dict, platform: str) -> tuple[dict, dict]:
    """(available profiles, dropped profiles with the reason) for a platform: a profile that holds a group
    without a recipe there is not published for it."""
    missing = set(pins["platforms"][platform].get("unavailable_groups", []))
    available, dropped = {}, {}
    for profile, members in pins["profiles"].items():
        bad = sorted(set(members) & missing)
        if bad:
            dropped[profile] = f"{', '.join(bad)} has no recipe on {platform}"
        else:
            available[profile] = list(members)
    return available, dropped


def image_version(pins: dict, name: str) -> str:
    for package in pins["image_deps"]["packages"]:
        if package["name"] == name:
            return package["version"]
    raise KeyError(name)


def versions(pins: dict) -> dict[str, str]:
    """Headline versions, for release titles and the SBOM."""
    return {
        "OpenUSD": pins["openusd"]["version"],
        "MaterialX": pins["materialx"]["version"],
        "OpenSubdiv": pins["opensubdiv"]["version"],
        "oneTBB": pins["onetbb"]["version"],
        "Embree": pins["embree"]["version"],
        "OIDN": pins["oidn"]["version"],
        "MDL SDK": pins["mdl_sdk"]["version"],
        "OpenVDB": pins["openvdb"]["version"],
        "OpenImageIO": image_version(pins, "openimageio"),
        "OpenColorIO": image_version(pins, "opencolorio"),
    }


def release_title(pins: dict) -> str:
    v = versions(pins)
    keys = ["OpenUSD", "MaterialX", "MDL SDK", "OpenVDB", "OpenImageIO", "OpenColorIO"]
    return f"stack-{pins['stack']}: " + ", ".join(f"{k} {v[k]}" for k in keys)


def shipped_sources(pins: dict, groups: set[str]) -> list[dict]:
    """iter_sources without the sources of groups that are not in `groups` (those a release ships)."""
    return [s for s in iter_sources(pins) if s.get("group") is None or s["group"] in groups]


def _github(repo: str, ref: str, host: str = "github.com") -> str:
    if host == "gitlab.com":
        return f"https://gitlab.com/{repo}/-/archive/{ref}/{repo.rsplit('/', 1)[-1]}-{ref}.tar.gz"
    return f"https://github.com/{repo}/archive/{ref}.tar.gz"


def cpm_package_name(package: dict) -> str:
    """The name of a package the file format plugins add with CPM, in the sources, the SBOM and
    share/licenses: distinct from the stack's own copy of a library (fmt is also in image_deps)."""
    return "usd-fileformats-" + package["name"].lower().replace("_", "-")


def iter_sources(pins: dict) -> list[dict]:
    """Every upstream download the builds make, as {name, version, url, alg, hash, platforms, kind}.

    kind "source" goes into the `sources` asset, "build-input" (compilers, prebuilt tools that
    are not shipped) into `build-inputs`, "git" entries are cloned at a commit (recorded, and
    mirrored as a git bundle). `platforms` is empty for all of them. "group" is set for the sources
    of a group a release may lack (shipped_sources).
    """
    out: list[dict] = []

    def add(name, version, url, alg, digest, kind="source", platforms=()):
        out.append({"name": name, "version": version, "url": url, "alg": alg, "hash": digest,
                    "kind": kind, "platforms": list(platforms)})

    for package in pins["image_deps"]["packages"]:
        add(package["name"], package["version"],
            _github(package["repository"], package["ref"], package.get("host", "github.com")),
            "sha512", package["sha512"])
    for key in ("openusd", "opensubdiv", "materialx"):
        p = pins[key]
        add(key, p["version"], _github(p["repository"], p["tag"]), "sha512", p["source_sha512"])
    t = pins["onetbb"]
    add("onetbb", t["version"], _github(t["repository"], t["tag"]), "sha512", t["source_sha512"])
    add("onetbb-windows", t["version"],
        f"https://github.com/{t['repository']}/releases/download/v{t['version']}/oneapi-tbb-{t['version']}-win.zip",
        "sha512", t["windows_sha512"], "build-input", ["windows-x86_64"])
    e = pins["embree"]
    add("embree", e["version"], _github(e["repository"], e["tag"]), "sha512", e["source_sha512"])
    add("embree-windows", e["version"],
        f"https://github.com/{e['windows_repository']}/releases/download/v{e['version']}/embree-{e['version']}.x64.windows.zip",
        "sha512", e["windows_sha512"], "build-input", ["windows-x86_64"])
    o = pins["oidn"]
    add("oidn", o["version"],
        f"https://github.com/RenderKit/oidn/releases/download/{o['tag']}/oidn-{o['version']}.src.tar.gz",
        "sha256", o["source_sha256"])
    ispc = o["ispc"]
    add("ispc-windows", ispc, f"https://github.com/ispc/ispc/releases/download/v{ispc}/ispc-v{ispc}-windows.zip",
        "sha256", o["ispc_sha256"], "build-input", ["windows-x86_64"])
    add("ispc-linux", ispc, f"https://github.com/ispc/ispc/releases/download/v{ispc}/ispc-v{ispc}-linux.tar.gz",
        "sha256", o["ispc_linux_sha256"], "build-input", ["linux-x86_64"])
    add("ispc-macos", ispc, f"https://github.com/ispc/ispc/releases/download/v{ispc}/ispc-v{ispc}-macOS.universal.tar.gz",
        "sha256", o["ispc_macos_sha256"], "build-input", ["macos-arm64"])
    s = pins["spirv_cross"]
    add("spirv-cross", s["version"], f"https://github.com/{s['repository']}/archive/refs/tags/{s['tag']}.tar.gz",
        "sha512", s["source_sha512"], "source", ["macos-arm64"])
    m = pins["mdl_sdk"]
    cl = m["clang_linux"]
    add("clang-linux", m["clang"], f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{m['clang']}/{cl['archive']}",
        "sha512", cl["sha512"], "build-input", ["linux-x86_64"])
    cm = m["clang_macos"]
    add("clang-macos", m["clang"], f"https://github.com/llvm/llvm-project/releases/download/llvmorg-{m['clang']}/{cm['archive']}",
        "sha256", cm["sha256"], "build-input", ["macos-arm64"])
    b = m["boost"]
    add("boost", b["version"], f"https://github.com/boostorg/boost/releases/download/{b['release']}/{b['release']}-cmake.tar.xz",
        "sha512", b["sha512"], "build-input", ["linux-x86_64", "macos-arm64"])
    add("boost-zip", b["version"], f"https://github.com/boostorg/boost/releases/download/{b['release']}/{b['release']}-cmake.zip",
        "sha512", b["sha512_zip"], "build-input", ["windows-x86_64"])
    lc = pins["python"]["linux_package"]["cpython"]
    add("cpython-linux", lc["version"], f"https://www.python.org/ftp/python/{lc['version']}/{lc['archive']}",
        "sha256", lc["sha256"], "source", ["linux-x86_64"])
    for lib in pins["python"]["linux_package"].get("static_libraries", []):
        add(lib["name"], lib["version"], lib["url"], "sha256", lib["sha256"], "source", ["linux-x86_64"])
    for name, package, platform in (("cpython-macos", "macos_package", "macos-arm64"),
                                    ("cpython-windows", "windows_package", "windows-x86_64")):
        c = pins["python"][package]
        add(name, c["cpython"],
            f"https://github.com/astral-sh/python-build-standalone/releases/download/{c['release']}/{c['archive']}".replace("+", "%2B"),
            "sha256", c["sha256"], "build-input", [platform])
    for text in pins["python_licences"]["files"]:
        add(f"cpython-licences-{text['file']}", pins["python"]["macos_package"]["cpython"], text["url"],
            "sha256", text["sha256"], "build-input", ["macos-arm64", "windows-x86_64"])
    o = pins["openvdb"]
    add("openvdb", o["version"], _github(o["repository"], o["tag"]), "sha512", o["source_sha512"])
    f = pins["usd_fileformats"]
    first = len(out)
    add("usd-fileformats", f["version"], _github(f["repository"], f["commit"]), "sha512", f["source_sha512"])
    # The packages CPM adds; CPM.cmake and the test framework are build inputs, the rest is linked in.
    for name, p in [("cpm.cmake", f["cpm"]["cpm_cmake"]), *((cpm_package_name(p), p) for p in f["cpm"]["packages"])]:
        url = (f"https://github.com/{p['repository']}/releases/download/{p['tag']}/{p['file']}" if p.get("file")
               else _github(p["repository"], p["commit"]))
        kind = "build-input" if name == "cpm.cmake" or p.get("tests_only") else "source"
        add(name, p["version"], url, "sha512", p["sha512"], kind)
    for entry in out[first:]:
        entry["group"] = "usd-fileformats"
    # Git checkouts: no archive hash, the commit is the pin.
    out.append({"name": "mdl-sdk", "version": m["version"], "url": f"https://github.com/{m['repository']}",
                "alg": "git", "hash": m["commit"], "kind": "git", "platforms": []})
    d = pins["dxc"]
    out.append({"name": "dxc", "version": d["commit"][:12], "url": f"https://github.com/{d['repository']}",
                "alg": "git", "hash": d["commit"], "kind": "git", "platforms": ["linux-x86_64"]})
    return out
