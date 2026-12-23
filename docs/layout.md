# Layout of a stack

## Prefix

All groups of a profile extract into one prefix. Files never overlap between groups: the packager
checks that the file lists of every profile are disjoint and `fetch_deps.py` refuses to overwrite a file.

```
<prefix>/
  bin/ lib/ include/            libraries, headers, tools (Windows: DLLs in bin/, OpenUSD's in lib/)
  python/                       Windows: the interpreter of usd-py312 (Linux and macOS: bin/, lib/)
  lib/cmake/ lib/pkgconfig/     CMake and pkg-config packages (relocated, see below)
  libraries/                    MaterialX data libraries (usd groups)
  share/licenses/<package>/     licence and notice files of every package
  share/prism-rt-deps/<group>.json   what the group carries about itself
  share/prism-rt-deps/manifest.json  the release manifest (written by fetch_deps.py)
  prism-deps.cmake              CMake initial-cache file (written by fetch_deps.py)
  .complete                     stamp: the extraction finished for this manifest
```

## Relocation

Build scripts install each component under the build root, and installed text files (`*.cmake`,
`*.pc`, `*.json`, scripts) contain those absolute paths. The packager replaces every spelling of the
build prefixes (forward slashes, backslashes, escaped backslashes) with the token named by
`prefix_token` in `pins.json`, and lists the changed files as `text_fixups` in the group description.
`fetch_deps.py` replaces the token with the final prefix in exactly those files after extraction. Only
installed generated files change, never sources. Binaries get no content rewrite: ELF files use
`$ORIGIN` run paths, Mach-O files `@rpath`/`@loader_path`, Windows DLLs are found with `bin/` and
`lib/` on `PATH` (`bin/` has the stack's oneTBB runtime, not the one of Embree's archive); the
checks in `tests/consumer/check_prefix.py` and the packager report anything else. On Linux the
packager rewrites one thing in the staged copies of ELF files: run path entries that name a
component prefix under the build root (some upstream projects write their install or link
directories there whatever `CMAKE_INSTALL_RPATH` says) become the same folder relative to `$ORIGIN`
in the merged prefix (`deps_lib/elf.py`, with patchelf). The build root itself is left as built.

OpenUSD's `usdMtlx` library holds the MaterialX library folder of the build. A program that reads
MaterialX through OpenUSD sets `PXR_MTLX_STDLIB_SEARCH_PATHS` to `<prefix>/libraries`.

On Windows, programs that use the `full` profile's OpenUSD also need `<prefix>/python` on `PATH`. A
Python that imports `pxr` sets `PXR_USD_WINDOWS_DLL_PATH` to `<prefix>/bin;<prefix>/lib`: without it
OpenUSD searches every folder of `PATH` before System32, and an old MSVC runtime there breaks the import.

NanoVDB's headers test `__cplusplus`: with MSVC, compile a C++20 project with `/Zc:__cplusplus`.

`package.py verify` reads the `DT_NEEDED` entries of every Linux ELF file in the archives and fails
the release when a profile's files need a library that neither the profile's prefix nor the system
provides. The system set is glibc, the GCC runtime (`libstdc++`, `libgcc_s`) and the OpenGL/X11
libraries (`deps_lib/elf.py` `SYSTEM_LIBRARIES`); everything else ships in the prefix or is linked
statically, so a prefix runs on any distribution newer than the build image.

## Manifest

`manifest.json` ([schema](../schema/manifest.schema.json)) names, per platform, every asset with its
SHA-256, size, file count, hash of its sorted file list, packages, the groups it links and conflicts
with, plus the profiles, the toolchain and the floors for consumers, and every upstream package with
its source URL, hash and licence. Groups only link groups of the same release.

Each group archive carries `share/prism-rt-deps/<group>.json` ([schema](../schema/group.schema.json)),
without hashes (an archive cannot hold its own).

## Redistribution

| Component | Licence | Notes |
|---|---|---|
| OpenUSD, OpenSubdiv | Tomorrow Open Source Technology licence (modified Apache 2.0) | licence and NOTICE shipped |
| MaterialX, OpenImageIO, Embree, oneTBB, OIDN, libktx, SPIRV-Cross | Apache-2.0 | |
| OpenColorIO, OpenEXR, Imath, pystring, OpenJPH, MDL SDK | BSD | MDL SDK `LICENSE_THIRDPARTY.md` shipped |
| zlib, minizip-ng | zlib | |
| libdeflate, fmt, robin-map, expat, yaml-cpp | MIT | |
| libffi | MIT | Linux: linked statically into CPython's `_ctypes` |
| bzip2 | bzip2-1.0.6 | Linux: linked statically into CPython's `_bz2` |
| xz (liblzma) | 0BSD | Linux: linked statically into CPython's `_lzma` |
| libuuid (util-linux) | BSD-3-Clause | Linux: linked statically into CPython's `_uuid` |
| zstd | BSD-3-Clause (dual with GPLv2: BSD taken) | |
| libjpeg-turbo | IJG, BSD-3-Clause, zlib | `README.ijg` shipped |
| libpng, libtiff, libwebp | their own permissive licences | libwebp `PATENTS` shipped |
| DXC | NCSA and Apache-2.0 with LLVM exception | |
| CPython | PSF | macOS and Windows: python-build-standalone's builds, without Tcl/Tk. They hold OpenSSL (Apache-2.0), libffi, expat (MIT), xz (0BSD), bzip2, zlib, mpdecimal (BSD-2-Clause), SQLite (public domain) and, on macOS, libuuid (BSD-3-Clause); licences in `share/licenses/cpython` |
| OpenVDB, NanoVDB | Apache-2.0 | compiled in: Blosc (BSD-3-Clause), FastLZ (MIT), LZ4 (BSD-2-Clause), Imath's half (BSD-3-Clause); licences in `share/licenses/openvdb` |
| USD file format plugins (glTF, OBJ) | Apache-2.0 | linked in: tinygltf, fmt, nlohmann/json (MIT), fast_float (Apache-2.0 or MIT); licences in `share/licenses/usd-fileformats-*` |

Not shipped: Boost headers, ISPC and the clang used to build the MDL SDK, CPM.cmake and googletest
(the file format plugins' build and tests) (build tools, mirrored in `build-inputs-<platform>`), PySide6 and Qt, PyOpenGL and NumPy (in the build's Python, left out of
the usd-py312 archive: consumers install them from PyPI, and pytest for PrismRT's Python tests),
CUDA/OptiX, the Vulkan SDK, Apple's Metal shader converter. Not built: GIF, JPEG 2000 (OpenJPEG),
LibRaw, libheif, FFmpeg, and libktx's ETC unpacker (`KTX_FEATURE_ETC_UNPACK=OFF`). The packager
fails on forbidden file patterns listed in `pins.json`.

## SBOM limits

`sbom.spdx.json` lists the upstream sources with their licences from `pins.json` and the hashes of
archive sources. Git-sourced packages carry their commit only, build inputs are not listed, and
`licenseConcluded` equals `licenseDeclared`.

## Symbols

Windows builds keep their `.pdb` files; they go to `*-symbols` archives of the same layout.
Archives above 1.9 GiB fail the build and must be split.
