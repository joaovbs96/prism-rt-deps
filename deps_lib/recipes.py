"""What builds each group on each platform: ordered script steps, the component prefixes they leave
under the build root, and the packages the group ships.

Steps are argument lists with placeholders, expanded by deps_lib/steps.py right before each step runs.
A step may be marked "needs_python" (the usd-py312 builds on Windows and macOS read python from PATH).

The Linux steps follow the manylinux build chain; the macOS and Windows steps follow the CI jobs of the
scripts' origin. Entries with "todo" have no script yet.
"""
from __future__ import annotations

import glob as globmod
from pathlib import Path

from .steps import SCRIPT_DIRS  # noqa: F401  (re-exported)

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
    },
}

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
    if group == "tools":
        if platform.startswith("linux"):
            return [{"name": "dxc", "version": pins["dxc"]["commit"][:12]}]
        if platform.startswith("macos"):
            return [{"name": "spirv-cross", "version": pins["spirv_cross"]["version"]}]
        return []
    raise KeyError(group)


def raw_steps(platform: str, group: str) -> list[dict]:
    recipe = RECIPES[platform][group]
    if "todo" in recipe:
        raise NotImplementedError(f"{platform}/{group}: {recipe['todo']}")
    return [step if isinstance(step, dict) else {"argv": step} for step in recipe["steps"]]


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
}


# Code every build runs besides its own scripts. Packaging (stage, relocate, elf, scan, archive, manifest,
# sbom, group, package.py) runs after the cache is restored, so it is not part of the key.
BUILD_CODE = ["deps_lib/steps.py"]
PLATFORM_BUILD_CODE = {"windows-x86_64": ["ci/msvc_env.ps1"]}  # the compiler environment of every step
# Files the build scripts call or import; part of a key when a script (or a helper it uses) names them.
SCRIPT_HELPERS = ["scripts/pin_commit.py", "scripts/windows/deps.psm1"]


def cache_paths(platform: str, group: str) -> list[str]:
    """What a group's CI cache holds, relative to the repository: the installed tree, not the archives.
    The base group keeps its whole build root (the other groups build on it); the others keep their
    component prefixes."""
    if group == "base":
        return ["build/root"]
    return [f"build/root/{pattern}" for pattern in RECIPES[platform][group].get("components", [])]


def _strip_comments(value):
    if isinstance(value, dict):
        return {k: _strip_comments(v) for k, v in value.items() if not k.startswith("_")}
    if isinstance(value, list):
        return [_strip_comments(v) for v in value]
    return value


def script_files(platform: str, group: str, repo: Path) -> list[str]:
    """The repository files a group's steps run: the scripts its steps name, and the helpers they use."""
    scripts = []
    for step in raw_steps(platform, group):
        for arg in step["argv"]:
            for placeholder, folder in (("{scripts}/", f"scripts/{SCRIPT_DIRS[platform]}/"), ("{unix}/", "scripts/unix/")):
                if arg.startswith(placeholder):
                    scripts.append(folder + arg[len(placeholder):])
    found = list(dict.fromkeys(scripts))
    for rel in found:  # grows while helpers are found
        text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        found += [h for h in SCRIPT_HELPERS if h not in found and Path(h).name in text]
    return sorted(found)


def cache_key(pins: dict, platform: str, group: str, repo: Path) -> str:
    """Key of a group's build: its pin sections, the platform's floors and recipe, the scripts its steps
    run, the step runner, and the keys of the groups it links (a rebuilt base rebuilds everything above
    it). Comments ("_" keys) and what only packaging reads are left out."""
    import hashlib
    import json
    h = hashlib.sha256()
    h.update(json.dumps(_strip_comments({s: pins[s] for s in PIN_SECTIONS[group]}), sort_keys=True).encode())
    floors = {k: v for k, v in pins["platforms"][platform].items() if k != "unavailable_groups"}
    h.update(json.dumps(_strip_comments(floors), sort_keys=True).encode())
    h.update(json.dumps(pins["groups"][group]["links"], sort_keys=True).encode())
    h.update(json.dumps(RECIPES[platform][group], sort_keys=True).encode())
    for rel in [*BUILD_CODE, *PLATFORM_BUILD_CODE.get(platform, []), *script_files(platform, group, repo)]:
        h.update(rel.encode())
        h.update((repo / rel).read_bytes().replace(b"\r\n", b"\n"))
    for linked in pins["groups"][group]["links"]:
        h.update(cache_key(pins, platform, linked, repo).encode())
    return h.hexdigest()[:24]
