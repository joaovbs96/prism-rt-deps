"""What builds each group on each platform: ordered script steps, the component prefixes they leave
under the build root, and the packages the group ships.

Steps are argument lists with placeholders, expanded by deps_lib/steps.py right before each step runs.

Units split a group's steps for the CI caches: each unit takes the next "steps" steps and leaves its
"outputs" (patterns under the build root, or under {work}); it is cached under a key of its own, made
of the "pins" it builds (sections or dotted paths of pins.json), its steps and scripts, and the keys of
the units it "links" ("<unit>" in the same group, "<group>/<unit>" in another). Pins a unit's scripts
read only to find a linked unit (oneTBB's version in the OpenUSD build) come in through that link.

The Linux steps follow the manylinux build chain; the macOS and Windows steps follow the CI jobs of the
scripts' origin. Entries with "todo" have no script yet. "package" holds changes to the staged tree:
files of the components to "drop" and files to "copy" to a second place.
"""
from __future__ import annotations

import glob as globmod
from pathlib import Path

from .pins import cpm_package_name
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
            "units": [
                {"name": "image", "steps": 1, "outputs": ["image-deps-*"], "pins": ["image_deps"]},
                {"name": "cpu", "steps": 1, "outputs": ["onetbb-*", "embree-*", "oidn-*"], "pins": ["onetbb", "embree", "oidn"]},
            ],
        },
        "usd-nopy": {
            "steps": [
                ["bash", "{scripts}/build_osd_materialx_linux.sh", "--no-render", "{work}/osd-materialx", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_usd_linux.sh", "--no-gpu", "--no-python", "{work}/usd", "{root}", "{jobs}"],
            ],
            "components": ["opensubdiv-*", "materialx-*", "openusd-*"],
            "units": [
                {"name": "osd-materialx", "steps": 1, "outputs": ["opensubdiv-*", "materialx-*"], "pins": ["opensubdiv", "materialx"]},
                {"name": "usd", "steps": 1, "outputs": ["openusd-*"], "pins": ["openusd"],
                 "links": ["osd-materialx", "base/image", "base/cpu"]},
            ],
        },
        "usd-py312": {
            "steps": [
                ["bash", "{scripts}/build_python_linux.sh", "--zlib", "{glob:image-deps-*}", "--packages", "{work}/python", "{root}", "{jobs}"],
                ["bash", "{scripts}/build_osd_materialx_linux.sh", "{work}/osd-materialx", "{root}", "{jobs}"],
                {"argv": ["bash", "{scripts}/build_usd_linux.sh", "{work}/usd", "{root}", "{jobs}"],
                 "env": {"PRISM_PYTHON_ROOT": "{glob:python-*}"}},
            ],
            "components": ["python-*", "opensubdiv-*", "materialx-*", "openusd-*"],
            "units": [
                {"name": "python", "steps": 1, "outputs": ["python-*"], "pins": ["python"], "links": ["base/image"]},
                {"name": "osd-materialx", "steps": 1, "outputs": ["opensubdiv-*", "materialx-*"], "pins": ["opensubdiv", "materialx"]},
                {"name": "usd", "steps": 1, "outputs": ["openusd-*"], "pins": ["openusd"],
                 "links": ["python", "osd-materialx", "base/image", "base/cpu"]},
            ],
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
            "units": [
                {"name": "mdl", "steps": 2, "outputs": ["mdl-sdk-*"], "pins": ["mdl_sdk"], "links": ["base/image"]},
            ],
        },
        "tools": {
            "steps": [["bash", "{scripts}/build_dxc_linux.sh", "{work}/dxc", "{root}", "{jobs}", "2"]],
            "components": ["dxc-vulkansdk-*"],
            "units": [
                {"name": "dxc", "steps": 1, "outputs": ["dxc-vulkansdk-*"], "pins": ["dxc"]},
            ],
        },
        "usd-fileformats": {
            "steps": [
                ["bash", "{scripts}/build_usd_fileformats_linux.sh", "--work-dir", "{work}/fileformats", "--root", "{root}",
                 "--usd-root", "{glob:openusd-*}", "--opensubdiv-root", "{glob:opensubdiv-*}",
                 "--materialx-root", "{glob:materialx-*}", "--image-deps-root", "{glob:image-deps-*}",
                 "--tbb-root", "{glob:onetbb-*}", "--python-root", "{glob:python-*}", "--jobs", "{jobs}"],
            ],
            "components": ["usd-fileformats-*"],
            "units": [
                {"name": "plugins", "steps": 1, "outputs": ["usd-fileformats-*"], "pins": ["usd_fileformats"],
                 "links": ["usd-py312/python", "usd-py312/osd-materialx", "usd-py312/usd", "base/image", "base/cpu"]},
            ],
        },
        "openvdb": {
            "steps": [
                ["bash", "{scripts}/build_openvdb_linux.sh", "--work-dir", "{work}/openvdb", "--root", "{root}",
                 "--tbb-root", "{glob:onetbb-*}", "--image-deps-root", "{glob:image-deps-*}", "--jobs", "{jobs}"],
            ],
            "components": ["openvdb-*"],
            "units": [
                {"name": "openvdb", "steps": 1, "outputs": ["openvdb-*"], "pins": ["openvdb"], "links": ["base/image", "base/cpu"]},
            ],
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
            "units": [
                {"name": "cpu", "steps": 2, "outputs": ["onetbb-*", "embree-*"], "pins": ["onetbb", "embree"]},
                {"name": "image", "steps": 1, "outputs": ["image-deps-*"], "pins": ["image_deps"]},
                {"name": "oidn", "steps": 1, "outputs": ["oidn-*"], "pins": ["oidn"], "links": ["cpu"]},
            ],
        },
        "usd-py312": {
            "steps": [
                ["bash", "{scripts}/fetch_python_macos.sh", "{work}/python", "{root}"],
                ["{glob:python-*/bin/python3}", "-m", "venv", "{root}/venv"],
                ["{root}/venv/bin/python", "-m", "pip", "install", "--disable-pip-version-check", "{pip_requirements}"],
                ["bash", "{scripts}/build_usd_stack_macos.sh", "--source-dir", "{work}/usd", "--prefix", "{root}/usd-stack",
                 "--tbb-root", "{glob:onetbb-*}", "--ocio-root", "{glob:image-deps-*}",
                 "--python", "{root}/venv/bin/python", "--jobs", "{jobs}", "--skip-pip-install"],
                ["bash", "{scripts}/fetch_python_licences_macos.sh", "{root}/cpython-licences"],
            ],
            "components": ["python-*", "cpython-licences", "usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
            "units": [
                # the venv is the Python the OpenUSD build runs; it is not shipped
                {"name": "python", "steps": 3, "outputs": ["python-*", "venv"], "pins": ["python"]},
                {"name": "usd", "steps": 1, "outputs": ["usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
                 "pins": ["openusd", "materialx", "opensubdiv"], "links": ["python", "base/cpu", "base/image"]},
                {"name": "python-licences", "steps": 1, "outputs": ["cpython-licences"], "pins": ["python_licences"]},
            ],
        },
        "usd-nopy": {
            "steps": [
                ["bash", "{scripts}/build_usd_stack_macos.sh", "--no-python", "--source-dir", "{work}/usd-nopy",
                 "--prefix", "{root}/usd-nopy", "--tbb-root", "{glob:onetbb-*}", "--ocio-root", "{glob:image-deps-*}",
                 "--jobs", "{jobs}"],
            ],
            "components": ["usd-nopy/osd", "usd-nopy/mtlx", "usd-nopy/usd"],
            "units": [
                {"name": "usd", "steps": 1, "outputs": ["usd-nopy/osd", "usd-nopy/mtlx", "usd-nopy/usd"],
                 "pins": ["openusd", "materialx", "opensubdiv"], "links": ["base/cpu", "base/image"]},
            ],
        },
        "mdl": {
            "steps": [
                ["bash", "{scripts}/build_clang_macos.sh", "{work}/clang", "{work}/tools", "{jobs}"],
                ["bash", "{unix}/build_mdl_sdk.sh", "{work}/mdl", "{root}", "{glob:image-deps-*}",
                 "{glob:{work}/tools/clang-*/bin/clang}", "{jobs}"],
            ],
            "components": ["mdl-sdk-*"],
            "units": [
                # clang builds from source here: a unit of its own, kept in the work folder (a build tool, not shipped)
                {"name": "clang", "steps": 1, "outputs": ["{work}/tools/clang-*"], "pins": ["mdl_sdk.clang", "mdl_sdk.clang_macos"]},
                {"name": "mdl", "steps": 1, "outputs": ["mdl-sdk-*"], "pins": ["mdl_sdk"], "links": ["clang", "base/image"]},
            ],
        },
        "tools": {
            "steps": [["bash", "{scripts}/build_spirv_cross_macos.sh", "{work}/spirv-cross", "{root}", "{jobs}"]],
            "components": ["spirv-cross-*"],
            "units": [
                {"name": "spirv-cross", "steps": 1, "outputs": ["spirv-cross-*"], "pins": ["spirv_cross"]},
            ],
        },
        "usd-fileformats": {
            "steps": [
                ["bash", "{scripts}/build_usd_fileformats_macos.sh", "--work-dir", "{work}/fileformats", "--root", "{root}",
                 "--usd-stack", "{root}/usd-stack", "--image-deps-root", "{glob:image-deps-*}",
                 "--tbb-root", "{glob:onetbb-*}", "--python-root", "{glob:python-*}", "--jobs", "{jobs}"],
            ],
            "components": ["usd-fileformats-*"],
            "units": [
                {"name": "plugins", "steps": 1, "outputs": ["usd-fileformats-*"], "pins": ["usd_fileformats"],
                 "links": ["usd-py312/python", "usd-py312/usd", "base/image", "base/cpu"]},
            ],
        },
        "openvdb": {
            "steps": [
                ["bash", "{scripts}/build_openvdb_macos.sh", "--work-dir", "{work}/openvdb", "--root", "{root}",
                 "--tbb-root", "{glob:onetbb-*}", "--image-deps-root", "{glob:image-deps-*}", "--jobs", "{jobs}"],
            ],
            "components": ["openvdb-*"],
            "units": [
                {"name": "openvdb", "steps": 1, "outputs": ["openvdb-*"], "pins": ["openvdb"], "links": ["base/image", "base/cpu"]},
            ],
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
            # Embree's archive carries its tutorials, an older oneTBB and an older MSVC runtime, which a
            # program that has bin/ on PATH would load; oneTBB's carries 32-bit and UWP builds
            "package": {"drop": ["bin/tbb*.dll", "lib/tbb*.lib", "bin/msvcp140*.dll", "bin/vcruntime140*.dll",
                                 "bin/concrt140.dll", "bin/embree_*", "bin/models/**", "src/**", "lib/ia32/**",
                                 "redist/ia32/**", "lib/intel64/vc14_uwp/**", "redist/intel64/vc14_uwp/**"],
                        "copy": {"redist/intel64/vc14/tbb12.dll": "bin/tbb12.dll",
                                 "redist/intel64/vc14/tbbmalloc.dll": "bin/tbbmalloc.dll"}},
            "units": [
                {"name": "image", "steps": 1, "outputs": ["image-deps-*"], "pins": ["image_deps"]},
                {"name": "cpu", "steps": 2, "outputs": ["prebuilt/tbb/oneapi-tbb-*", "prebuilt/embree", "oidn-*"],
                 "pins": ["onetbb", "embree", "oidn"]},
            ],
        },
        "usd-py312": {
            "steps": [
                PS + ["{scripts}/fetch_python_windows.ps1", "-WorkDir", "{work}/python", "-Root", "{root}"],
                {"argv": ["{glob:python-*/python/python.exe}", "-m", "pip", "install", "--disable-pip-version-check",
                          "--target", "{root}/usdview-modules", "{pip_requirements}"],
                 "env": {"PYTHONDONTWRITEBYTECODE": "1"}},
                PS + ["{scripts}/build_usd_stack.ps1", "-Prefix", "{root}/usd-stack", "-TbbRoot", "{glob:prebuilt/tbb/oneapi-tbb-*}",
                      "-OcioRoot", "{glob:image-deps-*}", "-PythonRoot", "{glob:python-*/python}",
                      "-PythonModules", "{root}/usdview-modules", "-SourceDir", "{work}/usd", "-Jobs", "{jobs}", "-KeepPdb"],
                PS + ["{scripts}/fetch_python_licences_windows.ps1", "-Prefix", "{root}/cpython-licences"],
            ],
            "components": ["python-*", "cpython-licences", "usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
            "units": [
                # usdview-modules holds the pip modules the OpenUSD build imports; it is not shipped
                {"name": "python", "steps": 2, "outputs": ["python-*", "usdview-modules"], "pins": ["python"]},
                {"name": "usd", "steps": 1, "outputs": ["usd-stack/osd", "usd-stack/mtlx", "usd-stack/usd"],
                 "pins": ["openusd", "materialx", "opensubdiv"], "links": ["python", "base/image", "base/cpu"]},
                {"name": "python-licences", "steps": 1, "outputs": ["cpython-licences"], "pins": ["python_licences"]},
            ],
        },
        "usd-nopy": {
            "steps": [
                PS + ["{scripts}/build_usd_stack.ps1", "-NoGpu", "-NoPython", "-Prefix", "{root}/usd-nopy",
                      "-TbbRoot", "{glob:prebuilt/tbb/oneapi-tbb-*}", "-OcioRoot", "{glob:image-deps-*}",
                      "-SourceDir", "{work}/usd-nopy", "-Jobs", "{jobs}", "-KeepPdb"],
            ],
            "components": ["usd-nopy/osd", "usd-nopy/mtlx", "usd-nopy/usd"],
            "units": [
                {"name": "usd", "steps": 1, "outputs": ["usd-nopy/osd", "usd-nopy/mtlx", "usd-nopy/usd"],
                 "pins": ["openusd", "materialx", "opensubdiv"], "links": ["base/image", "base/cpu"]},
            ],
        },
        "mdl": {
            "steps": [PS + ["{scripts}/build_mdl_sdk.ps1", "-Prefix", "{root}/mdl", "-WorkDir", "{work}/mdl",
                            "-ImageDepsPrefix", "{glob:image-deps-*}", "-Jobs", "{jobs}"]],
            "components": ["mdl"],
            "units": [
                {"name": "mdl", "steps": 1, "outputs": ["mdl"], "pins": ["mdl_sdk"], "links": ["base/image"]},
            ],
        },
        "tools": {"steps": [], "components": [], "units": []},
        "usd-fileformats": {"todo": "no Windows script for the file format plugins yet"},
        "openvdb": {
            "steps": [
                PS + ["{scripts}/build_openvdb_windows.ps1", "-WorkDir", "{work}/openvdb", "-Root", "{root}",
                      "-TbbRoot", "{glob:prebuilt/tbb/oneapi-tbb-*}", "-ImageDepsPrefix", "{glob:image-deps-*}", "-Jobs", "{jobs}"],
            ],
            "components": ["openvdb-*"],
            "units": [
                {"name": "openvdb", "steps": 1, "outputs": ["openvdb-*"], "pins": ["openvdb"], "links": ["base/image", "base/cpu"]},
            ],
        },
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
            if platform.startswith("linux"):
                out.append({"name": "cpython", "version": pins["python"]["linux_package"]["cpython"]["version"]})
            else:
                package = "macos_package" if platform.startswith("macos") else "windows_package"
                out.append({"name": "cpython", "version": pins["python"][package]["cpython"]})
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


# Code every build runs besides its own scripts. Packaging (stage, relocate, elf, scan, archive, manifest,
# sbom, group, package.py) runs after the cache is restored, so it is not part of a key.
BUILD_CODE = ["deps_lib/steps.py"]
PLATFORM_BUILD_CODE = {"windows-x86_64": ["ci/msvc_env.ps1"]}  # the compiler environment of every step
# Files the build scripts call or import; part of a key when a script (or a helper it uses) names them.
SCRIPT_HELPERS = ["scripts/pin_commit.py", "scripts/windows/deps.psm1"]
# Projects the build scripts configure: every file is part of a key when a script names the folder.
SCRIPT_PROJECTS = ["scripts/openvdb_check"]
# Slots of .github/actions/build-group: units per group, and base units a later group restores.
MAX_UNITS = 4
MAX_BASE_UNITS = 3
# Where CI builds (--root, --work) and the file ci/toolchain.py writes, kept with the base group's first unit.
CI_ROOT, CI_WORK, TOOLCHAIN = "build/root", "build/work", "toolchain.json"


def units(platform: str, group: str) -> list[dict]:
    raw_steps(platform, group)  # a todo group has no units
    return RECIPES[platform][group]["units"]


def _unit(platform: str, group: str, name: str) -> dict:
    for unit in units(platform, group):
        if unit["name"] == name:
            return unit
    raise KeyError(f"{platform}/{group}: no unit {name}")


def unit_steps(platform: str, group: str, name: str) -> list[dict]:
    """The steps of one unit: the group's steps after those of the units before it."""
    start = 0
    for unit in units(platform, group):
        if unit["name"] == name:
            return raw_steps(platform, group)[start:start + unit["steps"]]
        start += unit["steps"]
    raise KeyError(f"{platform}/{group}: no unit {name}")


def _strip_comments(value):
    if isinstance(value, dict):
        return {k: _strip_comments(v) for k, v in value.items() if not k.startswith("_")}
    if isinstance(value, list):
        return [_strip_comments(v) for v in value]
    return value


def _pin_value(pins: dict, dotted: str):
    cur = pins
    for part in dotted.split("."):
        cur = cur[part]
    return _strip_comments(cur)


def script_files(platform: str, group: str, repo: Path, unit: str | None = None) -> list[str]:
    """The repository files a group's (or one unit's) steps run: the scripts the steps name, and the
    helpers those use."""
    scripts = []
    for step in unit_steps(platform, group, unit) if unit else raw_steps(platform, group):
        for arg in step["argv"]:
            for placeholder, folder in (("{scripts}/", f"scripts/{SCRIPT_DIRS[platform]}/"), ("{unix}/", "scripts/unix/")):
                if arg.startswith(placeholder):
                    scripts.append(folder + arg[len(placeholder):])
    found = list(dict.fromkeys(scripts))
    projects: set[str] = set()
    for rel in found:  # grows while helpers are found
        text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        found += [h for h in SCRIPT_HELPERS if h not in found and Path(h).name in text]
        found += [f.relative_to(repo).as_posix() for p in SCRIPT_PROJECTS if p not in projects and Path(p).name in text
                  for f in sorted((repo / p).iterdir())]
        projects |= {p for p in SCRIPT_PROJECTS if Path(p).name in text}
    return sorted(found)


def _link(group: str, ref: str) -> tuple[str, str]:
    return tuple(ref.split("/", 1)) if "/" in ref else (group, ref)


def unit_hash(pins: dict, platform: str, group: str, name: str, repo: Path) -> str:
    """A unit's build: its pins, the platform's floors, its steps, the scripts they run, the step runner,
    and the hashes of the units it links. Comments ("_" keys) and what only packaging reads are left out."""
    import hashlib
    import json
    unit = _unit(platform, group, name)
    h = hashlib.sha256()
    h.update(json.dumps({p: _pin_value(pins, p) for p in unit["pins"]}, sort_keys=True).encode())
    floors = {k: v for k, v in pins["platforms"][platform].items() if k != "unavailable_groups"}
    h.update(json.dumps(_strip_comments(floors), sort_keys=True).encode())
    flags = {k: v for k, v in RECIPES[platform][group].items() if k not in ("steps", "components", "units", "package")}
    h.update(json.dumps({"unit": unit, "steps": unit_steps(platform, group, name), "flags": flags},
                        sort_keys=True).encode())
    for rel in [*BUILD_CODE, *PLATFORM_BUILD_CODE.get(platform, []), *script_files(platform, group, repo, name)]:
        h.update(rel.encode())
        h.update((repo / rel).read_bytes().replace(b"\r\n", b"\n"))
    for ref in unit.get("links", []):
        h.update(unit_hash(pins, platform, *_link(group, ref), repo).encode())
    return h.hexdigest()[:24]


def unit_key(pins: dict, platform: str, group: str, name: str, repo: Path) -> str:
    return f"deps-{platform}-{group}-{name}-{unit_hash(pins, platform, group, name, repo)}"


def unit_paths(platform: str, group: str, name: str) -> list[str]:
    """What a unit's CI cache holds, relative to the repository: its installed tree, not archives."""
    paths = [f"{CI_WORK}/{o[len('{work}/'):]}" if o.startswith("{work}/") else f"{CI_ROOT}/{o}"
             for o in _unit(platform, group, name)["outputs"]]
    if group == "base" and units(platform, group)[0]["name"] == name:
        paths.append(f"{CI_ROOT}/{TOOLCHAIN}")
    return paths


def cache_plan(pins: dict, platform: str, group: str, repo: Path) -> dict:
    """The CI cache entries of a group, in build order, and those of the base units it builds on (the
    build root its steps and its packaging read)."""
    if set(pins["groups"][group]["links"]) - {"base"}:
        raise ValueError(f"{platform}/{group}: the build-group action restores the base group only")

    def entries(g):
        return [{"name": u["name"], "key": unit_key(pins, platform, g, u["name"], repo),
                 "paths": unit_paths(platform, g, u["name"])} for u in units(platform, g)]
    plan = {"units": entries(group), "base": entries("base") if "base" in pins["groups"][group]["links"] else []}
    if len(plan["units"]) > MAX_UNITS or len(plan["base"]) > MAX_BASE_UNITS:
        raise ValueError(f"{platform}/{group}: more units than the build-group action has slots")
    return plan


def resolve_outputs(platform: str, group: str, name: str, root: Path, work: Path) -> list[Path]:
    """A unit's outputs after its steps ran; fails when one is missing, so an empty tree is never cached."""
    found: list[Path] = []
    for pattern in _unit(platform, group, name)["outputs"]:
        full = str(work / pattern[len("{work}/"):]) if pattern.startswith("{work}/") else str(root / pattern)
        hits = sorted(globmod.glob(full))
        if not hits:
            raise FileNotFoundError(f"{platform}/{group}/{name}: no output matches {pattern}")
        found += [Path(h) for h in hits]
    return found
