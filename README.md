# prism-rt-deps

Prebuilt, versioned builds of the third-party libraries PrismRT links, and the scripts that make them.
Every library is built from its stock upstream sources (no patches, forks or overlays). A release is
a set of archives per platform that extract into one prefix, with a manifest that names every file,
hash and package.

Releases are tagged `stack-<N>`. A tag is one immutable GitHub release of the archives that CI built
and tested on `main` for the tagged commit.

## Using a release

```
python consume/fetch_deps.py --profile full
```

`fetch_deps.py` is standard-library Python (3.12 or newer). It reads `pins.json` to learn the stack,
downloads `manifest.json` and the archives of your platform's profile, verifies every SHA-256 (and the
attestations when `gh` is installed and `--verify-attestations` is given), extracts into one prefix, and
prints the prefix. It also writes `<prefix>/prism-deps.cmake`, a CMake initial-cache file:

```
cmake -C <prefix>/prism-deps.cmake -S . -B build
```

or just `-DCMAKE_PREFIX_PATH=<prefix>`, on Windows with the `full` profile also
`-DPython3_ROOT_DIR=<prefix>/python`: OpenUSD's package config would take an installed Python 3.12.

A lock file is required: `--lock <file>` checks the downloaded `manifest.json` against the recorded
stack, release commit and manifest SHA-256 (and the checkout's commit when the repository is a
submodule). Without it a replaced release could not be told from a good one, because the manifest and
the archives come from the same place; so `--update-lock <file>` (trust on first use: review the diff of
the lock) writes it, and `--no-lock` accepts the manifest as downloaded and is meant for bootstrapping
and this repository's own CI. A complete extraction that matches the lock is reused without network.
Fetches on one cache folder run one at a time. Interrupted downloads resume and are checked by size and
SHA-256 before use.

Where it extracts: `PRISM_DEPS_DIR`, else `%LOCALAPPDATA%\PrismRT\deps`, `~/Library/Caches/PrismRT/deps`
or `~/.cache/prismrt/deps` (the folder name is historical; any project may use them). Keep the folder short on Windows. Offline use: put the archives and
`manifest.json` in a folder and pass `--assets-dir` and `--manifest`; behind a mirror, `--base-url`
or `PRISM_DEPS_BASE_URL`. More in [docs/layout.md](docs/layout.md).

## Profiles and groups

A consumer asks for a profile; a profile is a list of groups.

| Group | Contents |
|---|---|
| `base` | oneTBB, the image libraries (OpenImageIO, OpenColorIO, OpenEXR, libktx, ...), Embree, OIDN |
| `usd-py312` | CPython 3.12, OpenSubdiv, MaterialX, OpenUSD with Python bindings, imaging and usdview |
| `usd-nopy` | OpenSubdiv, MaterialX, OpenUSD without Python, GL and usdview (nothing links a versioned Python) |
| `mdl` | NVIDIA MDL SDK, built without CUDA |
| `tools` | DXC (Linux), SPIRV-Cross (macOS); empty on Windows |
| `usd-fileformats` | The glTF and OBJ file format plugins for OpenUSD (links `usd-py312`) |
| `openvdb` | OpenVDB and the NanoVDB headers (links `base`) |

`usd-py312` and `usd-nopy` use the same file names and exclude each other.

| Profile | Groups |
|---|---|
| `full` | `base`, `usd-py312`, `mdl`, `tools`, `openvdb` |
| `wheel` | `base`, `usd-nopy`, `mdl`, `tools`, `openvdb` |
| `usd-plugins` | `base`, `usd-nopy` |

Besides the groups a release carries `*-symbols` archives (debug symbols), `sources` (every upstream
source archive as hashed in `pins.json`), `build-inputs-<platform>` (compilers and prebuilt tools the
builds use and the archives do not contain), `manifest.json`, `SHA256SUMS` and `sbom.spdx.json`. Asset
names are `prism-rt-deps-stack-<N>-<platform>-<group>.tar.xz`.

## Platforms

| Platform | Built on | Floor for consumers |
|---|---|---|
| `windows-x86_64` | `windows-2022` hosted runner, MSVC v143 | the same or a newer MSVC toolset |
| `linux-x86_64` | `manylinux_2_28` image (pinned by digest), gcc-toolset | glibc 2.28, libstdc++ of the same or a newer GCC, same C++ ABI |
| `macos-arm64` | `macos-26` hosted runner | macOS 14.0 deployment target |

There is no macOS x86_64, Windows ARM64 or Linux aarch64 build. `usd-fileformats` has macOS and Linux
recipes (`pins.json` `unavailable_groups`), is in no profile and is not built by CI yet. The Windows
MSVC floor is the same toolset or newer because the C++ ABI of the DLLs must match. The manifest
records the exact compiler, SDK, CMake and runner image of every release.

## Building

```
python build.py validate-pins
python build.py plan  --platform linux-x86_64 --group usd-nopy
python build.py build --platform linux-x86_64 --group base --work build/work --root build/root --out build/out
python package.py release --in build/out --out build/release --commit <sha>
```

`build.py build` runs a group's scripts from `scripts/<os>/` into `--root`, which must hold the build
roots of the groups it links (the base group first). It stages only what the group added, replaces
build-machine prefixes in installed text files by a token, checks for forbidden files and leftovers,
and writes the archive. A failing build step is retried once and the retry is logged. Downloads retry
with exponential backoff and are hash-checked before use. `--no-package` stops after the steps, and
`build.py package` packages a build root built earlier: CI caches the installed trees, not the
archives, and packages on every run.

Requirements per platform are in the headers of the scripts: a C++ toolchain, CMake, Ninja, Python 3.12;
Visual Studio 2022 on Windows; on macOS Xcode with its Metal Toolchain (OIDN's Metal device compiles
Metal shaders; Xcode 26 and newer install the toolchain with `xcodebuild -downloadComponent MetalToolchain`).
A full group build takes hours
and several GB of disk. Without building you can run `validate-pins`, `plan` and the unit tests
(`PYTHONPATH=. python -m unittest discover -s tests/unit`).

Every git-sourced dependency is checked after the clone against the commit pinned in `pins.json`.

## Trust model

A release is immutable and published only by CI from a signed `stack-<N>` tag whose signer is listed in
`.github/TAGGERS`. It promotes the archives of the CI run on `main` for the tagged commit after checking
the build-provenance attestation that run made for each of them. Each asset is attested again, the manifest lists every SHA-256, and a consumer's lock pins
the manifest. Verification commands are in [docs/bumping.md](docs/bumping.md). The repository settings
must enable immutable releases, protect `main`, and require a reviewer on the `release` environment.

## Contributing

Propose a version change as a pull request that edits `pins.json` ([docs/bumping.md](docs/bumping.md)).
CI validates the pins, runs the unit tests and lints the workflows; platform builds run after merge.
Each build unit (a script and what it installs) is cached under a key made of its pins, its scripts and
the units it links, so a change rebuilds only the units it touches, and a failed run resumes at the unit
that failed. A maintainer signs and pushes the tag and approves the publish.

## Updating a dependency

See [docs/bumping.md](docs/bumping.md).

## Repository layout

```
pins.json            every version, URL, hash and build input
build.py             build one group and package it
package.py           assemble a release folder (manifest, SHA256SUMS, SBOM, mirrors), verify one
consume/             fetch_deps.py, the consumer
deps_lib/            download, archive, relocation, scan, manifest and SBOM code
scripts/             the per-platform build scripts
schema/              manifest and group description schemas
tests/unit/          offline tests (python -m unittest discover -s tests/unit)
tests/consumer/      a CMake project and a prefix scan that run against an extracted prefix
.github/             workflows: ci.yml, build-platform.yml, release.yml
```

## License

Apache-2.0 for the scripts and tooling ([LICENSE](LICENSE)). Each library keeps its own license; the
archives carry them under `share/licenses/<package>/`.
