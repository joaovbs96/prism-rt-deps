"""What builds each group on each platform: ordered script steps, the component prefixes they leave
under the build root, and the packages the group ships.

Steps are argument lists with placeholders:
  {scripts}        the platform's script folder      {work}   a work folder (one per run)
  {root}           the build root the scripts install into
  {jobs}           parallel jobs                      {glob:<pattern>}   the one match of a pattern
                   (relative patterns are under {root}, absolute ones are taken as they are)
  {pin:<a.b.c>}    a value of pins.json               {pip_requirements}  the pinned pip modules
A step may be marked "needs_python" (the usd-py312 builds on Windows and macOS read python from PATH).

The Linux steps follow the manylinux build chain; the macOS and Windows steps follow the CI jobs of the
scripts' origin. Entries with "todo" have no script yet.
"""
from __future__ import annotations

import glob as globmod
import re
from pathlib import Path

from .pins import cpm_package_name

PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]

RECIPES: dict[str, dict[str, dict]] = {
    "linux-x86_64": {
        "base": {
            "steps": [
                ["bash", "{scripts}/build_image_deps_linux.sh", "{work}/image", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_tbb_embree_oidn_linux.sh", "{work}/cpu", "{root}", "{jobs}"],
            ],
            "components": ["image-deps-*", "onetbb-*", "embree-*", "oidn-*"],
        },
        "usd-nopy": {
            "steps": [
                ["bash", "{scripts}/build_osd_materialx_linux.sh", "--no-render", "{work}/osd-materialx", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_usd_linux.sh", "--no-gpu", "--no-python", "{work}/usd", "{root}", "{jobs}"],
            ],
            "components": ["opensubdiv-*", "materialx-*", "openusd-*"],
        },
        "usd-py312": {
            "steps": [
                ["bash", "{scripts}/build_python_linux.sh", "--zlib", "{glob:image-deps-*}", "--packages", "{work}/python", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_osd_materialx_linux.sh", "{work}/osd-materialx", "{root}", "{jobs}"],
                {"argv": ["bash", "{scripts}/build_usd_linux.sh", "{work}/usd", "{root}", "{jobs}"],
                 "env": {"PRISM_PYTHON_ROOT": "{glob:python-*}"}},
            ],
            "components": ["python-*", "opensubdiv-*", "materialx-*", "openusd-*"],
        },
        "mdl": {
            "steps": [
                ["bash", "{scripts}/fetch_clang_linux.sh", "{work}/mdl", "{work}/mdl/tools"],
                # Make: the SDK's rules with several outputs and a depfile need Ninja 1.10; the
                # manylinux_2_28 image has 1.8.
                {"argv": ["bash", "{unix}/build_mdl_sdk.sh", "{work}/mdl", "{root}", "{glob:image-deps-*}",
                          "{glob:{work}/mdl/tools/clang-*/bin/clang}", "{jobs}"],
                 "env": {"CMAKE_GENERATOR": "Unix Makefiles"}},
            ],
            "components": ["mdl-sdk-*"],
        },
        "tools": {
            "steps": [["bash", "{scripts}/build_dxc_linux.sh", "{work}/dxc", "{root}", "{jobs}", "2"]],
            "components": ["dxc-vulkansdk-*"],
        },
        "usd-fileformats": {"todo": "no Linux script for the file format plugins yet"},
        "openvdb": {
            "steps": [
                ["bash", "{scripts}/build_openvdb_linux.sh", "--work-dir", "{work}/openvdb", "--root", "{root}",
                 "--tbb-root", "{glob:onetbb-*}", "--image-deps-root", "{glob:image-deps-*}", "--jobs", "{jobs}"],
            ],
            "components": ["openvdb-*"],
        },
    },
    "macos-arm64": {
        "base": {
            "steps": [
                ["bash", "{scripts}/build_onetbb_macos.sh", "{work}/tbb", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_embree_macos.sh", "{work}/embree", "{root}", "{glob:onetbb-*}", "{jobs}"],
                ["bash", "{scripts}/build_image_deps_macos.sh", "{work}/image", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_oidn_macos.sh", "--work-dir", "{work}/oidn", "--prefix", "{root}/oidn-{pin:oidn.version}",
                 "--tbb-root", "{glob:onetbb-*}", "--jobs", "{jobs}"],
            ],
            "components": ["image-deps-*", "onetbb-*", "embree-*", "oidn-*"],
        },
        "usd-py312": {
            "steps": [
                ["bash", "{scripts}/fetch_python_macos.sh", "{work}/python", "{root}"],
                ["{glob:python-*/bin/python3}", "-m", "venv", "{root}/venv"],
                ["{root}/venv/bin/python", "-m", "pip", "install", "--disable-pip-version-check", "{pip_requirements}"],
                ["bash", "{scripts}/build_usd_stack_macos.sh", "--source-dir", "{work}/usd", "--prefix", "{root}/usd-stack",
                 "--tbb-root", "{glob:onetbb-*}", "--ocio-root", "{glob:image-deps-*}",
                 "--python", "{root}/venv/bin/python", "--jobs", "{jobs}", "--skip-pip-install"],
            ],
            "components": ["python-*", "usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
        },
        "usd-nopy": {"todo": "build_usd_stack_macos.sh has no option for OpenUSD without Python, GL and usdview"},
        "mdl": {
            "steps": [
                ["bash", "{scripts}/build_clang_macos.sh", "{work}/clang", "{work}/tools", "{jobs}"],
                ["bash", "{unix}/build_mdl_sdk.sh", "{work}/mdl", "{root}", "{glob:image-deps-*}",
                 "{glob:{work}/tools/clang-*/bin/clang}", "{jobs}"],
            ],
            "components": ["mdl-sdk-*"],
        },
        "tools": {
            "steps": [["bash", "{scripts}/build_spirv_cross_macos.sh", "{work}/spirv-cross", "{root}", "{jobs}"]],
            "components": ["spirv-cross-*"],
        },
        "usd-fileformats": {
            "steps": [
                ["bash", "{scripts}/build_usd_fileformats_macos.sh", "--work-dir", "{work}/fileformats", "--root", "{root}",
                 "--usd-stack", "{root}/usd-stack", "--image-deps-root", "{glob:image-deps-*}",
                 "--tbb-root", "{glob:onetbb-*}", "--python-root", "{glob:python-*}", "--jobs", "{jobs}"],
            ],
            "components": ["usd-fileformats-*"],
        },
        "openvdb": {
            "steps": [
                ["bash", "{scripts}/build_openvdb_macos.sh", "--work-dir", "{work}/openvdb", "--root", "{root}",
                 "--tbb-root", "{glob:onetbb-*}", "--image-deps-root", "{glob:image-deps-*}", "--jobs", "{jobs}"],
            ],
            "components": ["openvdb-*"],
        },
    },
    "windows-x86_64": {
        "base": {
            "steps": [
                PS + ["{scripts}/build_image_deps_windows.ps1", "-WorkDir", "{work}/image", "-Root", "{root}", "-Jobs", "{jobs}"],
                PS + ["{scripts}/fetch_prebuilt.ps1", "-Prefix", "{root}/prebuilt", "-Components", "tbb,embree"],
                PS + ["{scripts}/build_oidn.ps1", "-TbbRoot", "{glob:prebuilt/tbb/oneapi-tbb-*}", "-WorkDir", "{work}/oidn",
                      "-Prefix", "{root}/oidn-{pin:oidn.version}", "-Jobs", "{jobs}"],
            ],
            "components": ["image-deps-*", "prebuilt/tbb/oneapi-tbb-*", "prebuilt/embree", "oidn-*"],
        },
        "usd-py312": {
            "steps": [PS + ["{scripts}/build_usd_stack.ps1", "-Prefix", "{root}/usd-stack", "-TbbRoot", "{glob:prebuilt/tbb/oneapi-tbb-*}",
                            "-OcioRoot", "{glob:image-deps-*}", "-SourceDir", "{work}/usd", "-Jobs", "{jobs}", "-KeepPdb"]],
            "needs_python": True,
            "components": ["usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
        },
        "usd-nopy": {"todo": "build_usd_stack.ps1 has no option for OpenUSD without Python, Storm and usdview"},
        "mdl": {
            "steps": [PS + ["{scripts}/build_mdl_sdk.ps1", "-Prefix", "{root}/mdl", "-WorkDir", "{work}/mdl",
                            "-ImageDepsPrefix", "{glob:image-deps-*}", "-Jobs", "{jobs}"]],
            "components": ["mdl"],
        },
        "tools": {"steps": [], "components": []},
        "usd-fileformats": {"todo": "no Windows script for the file format plugins yet"},
        "openvdb": {"todo": "no Windows script for OpenVDB yet"},
    },
}

SCRIPT_DIRS = {"linux-x86_64": "linux", "macos-arm64": "macos", "windows-x86_64": "windows"}

BASE_PACKAGES = ["onetbb", "embree", "oidn"]


def todo_groups(platform: str) -> list[str]:
    return sorted(g for g, r in RECIPES[platform].items() if "todo" in r)


def group_packages(pins: dict, platform: str, group: str) -> list[dict]:
    """The packages a group ships, as [{name, version}] (names as in the licence folders)."""
    def v(section):
        return {"name": section, "version": pins[section]["version"]}
    if group == "base":
        out = [v(s) for s in BASE_PACKAGES]
        out += [{"name": p["name"], "version": p["version"]} for p in pins["image_deps"]["packages"]]
        return out
    if group in ("usd-py312", "usd-nopy"):
        out = [v("opensubdiv"), v("materialx"), v("openusd")]
        if group == "usd-py312":
            cpython = pins["python"]["linux_package"]["cpython"]["version"] if platform.startswith("linux") \
                else pins["python"]["macos_package"]["cpython"] if platform.startswith("macos") else pins["python"]["version"]
            out.append({"name": "cpython", "version": cpython})
            if platform.startswith("linux"):
                # linked statically into CPython's extension modules
                out += [{"name": lib["name"], "version": lib["version"]}
                        for lib in pins["python"]["linux_package"].get("static_libraries", [])]
        return out
    if group == "mdl":
        return [{"name": "mdl-sdk", "version": pins["mdl_sdk"]["version"]}]
    if group == "usd-fileformats":
        fileformats = pins["usd_fileformats"]
        return [{"name": "usd-fileformats", "version": fileformats["version"]}] + \
            [{"name": cpm_package_name(p), "version": p["version"]}
             for p in fileformats["cpm"]["packages"] if not p.get("tests_only")]
    if group == "openvdb":
        return [{"name": "openvdb", "version": pins["openvdb"]["version"]}]
    if group == "tools":
        if platform.startswith("linux"):
            return [{"name": "dxc", "version": pins["dxc"]["commit"][:12]}]
        if platform.startswith("macos"):
            return [{"name": "spirv-cross", "version": pins["spirv_cross"]["version"]}]
        return []
    raise KeyError(group)


def _pin(pins: dict, dotted: str) -> str:
    cur = pins
    for part in dotted.split("."):
        cur = cur[part]
    return str(cur)


def _glob(pattern: str, root: Path) -> str:
    full = pattern if re.match(r"^([A-Za-z]:)?[/\\]", pattern) else str(root / pattern)
    hits = sorted(globmod.glob(full))
    if len(hits) != 1:
        raise FileNotFoundError(f"{pattern}: expected one match, found {len(hits)} ({full})")
    return hits[0]


def expand(arg: str, ctx: dict) -> list[str]:
    """Expands one placeholder-bearing argument; {pip_requirements} yields several."""
    if arg == "{pip_requirements}":
        packages = ctx["pins"]["python"]["packages"]
        return [f"{k}=={packages[k]}" for k in sorted(packages)]
    # innermost first, so {glob:{work}/x} works
    for _ in range(4):
        new = arg.replace("{scripts}", ctx["scripts"]).replace("{unix}", ctx["unix"]) \
                 .replace("{work}", ctx["work"]).replace("{root}", ctx["root"]).replace("{jobs}", str(ctx["jobs"]))
        new = re.sub(r"\{pin:([\w.]+)\}", lambda m: _pin(ctx["pins"], m.group(1)), new)
        new = re.sub(r"\{glob:([^{}]+)\}", lambda m: _glob(m.group(1), Path(ctx["root"])), new)
        if new == arg:
            break
        arg = new
    return [arg]


def make_context(pins: dict, platform: str, work: Path, root: Path, jobs: int, repo: Path) -> dict:
    return {"pins": pins, "work": str(work).replace("\\", "/"), "root": str(root).replace("\\", "/"), "jobs": jobs,
            "scripts": str(repo / "scripts" / SCRIPT_DIRS[platform]).replace("\\", "/"),
            "unix": str(repo / "scripts" / "unix").replace("\\", "/")}


def raw_steps(platform: str, group: str) -> list[dict]:
    recipe = RECIPES[platform][group]
    if "todo" in recipe:
        raise NotImplementedError(f"{platform}/{group}: {recipe['todo']}")
    return [step if isinstance(step, dict) else {"argv": step} for step in recipe["steps"]]


def expand_step(spec: dict, ctx: dict) -> dict:
    """Expands one step right before it runs (globs need the earlier steps' output)."""
    return {"argv": [out for a in spec["argv"] for out in expand(a, ctx)],
            "env": {k: expand(v, ctx)[0] for k, v in spec.get("env", {}).items()}}


def resolve_components(platform: str, group: str, root: Path) -> list[Path]:
    recipe = RECIPES[platform][group]
    found: list[Path] = []
    for pattern in recipe.get("components", []):
        hits = sorted(globmod.glob(str(root / pattern)))
        if not hits:
            raise FileNotFoundError(f"{platform}/{group}: no component matches {pattern} under {root}")
        found += [Path(h) for h in hits]
    return found


def stack_components(platform: str, root: Path) -> list[Path]:
    """The component prefixes of every group of the platform found under the build root.

    All of a profile's groups extract into one prefix, so a path into any group's component (USD's
    CMake files naming the base group's OpenColorIO or oneTBB) maps to the prefix, wherever the
    component sits under the root (onetbb-*, prebuilt/tbb/oneapi-tbb-*, usd-stack/usd). Groups not
    built under this root are skipped.
    """
    found: list[Path] = []
    for recipe in RECIPES[platform].values():
        for pattern in recipe.get("components", []):
            found += [Path(h) for h in sorted(globmod.glob(str(Path(root) / pattern))) if Path(h).is_dir()]
    return list(dict.fromkeys(found))


PIN_SECTIONS = {
    "base": ["onetbb", "embree", "oidn", "image_deps"],
    "usd-py312": ["openusd", "materialx", "opensubdiv", "python"],
    "usd-nopy": ["openusd", "materialx", "opensubdiv"],
    "mdl": ["mdl_sdk"],
    "tools": ["dxc", "spirv_cross"],
    "usd-fileformats": ["usd_fileformats"],
    "openvdb": ["openvdb"],
}


def cache_key(pins: dict, platform: str, group: str, repo: Path) -> str:
    """Key of a group's build: its pin sections, the platform's floors and recipe, the build code and the
    scripts it runs, and the keys of the groups it links (a rebuilt base rebuilds everything above it)."""
    import hashlib
    import json
    h = hashlib.sha256()
    h.update(json.dumps({s: pins[s] for s in PIN_SECTIONS[group]}, sort_keys=True).encode())
    h.update(json.dumps(pins["platforms"][platform], sort_keys=True).encode())
    h.update(json.dumps(pins["groups"][group], sort_keys=True).encode())
    h.update(json.dumps(RECIPES[platform][group], sort_keys=True).encode())
    code = sorted([*(repo / "scripts" / SCRIPT_DIRS[platform]).glob("*"), *(repo / "scripts" / "unix").glob("*"),
                   *(repo / "deps_lib").glob("*.py"), repo / "build.py"])
    for path in code:
        if path.is_file():
            h.update(path.name.encode())
            h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    for linked in pins["groups"][group]["links"]:
        h.update(cache_key(pins, platform, linked, repo).encode())
    return h.hexdigest()[:24]
