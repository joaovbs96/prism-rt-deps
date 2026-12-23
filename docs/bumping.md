# Updating a dependency

A stack revision is one commit of this repository that edits `pins.json`, and a `stack-<N>` tag on
it. A project that uses the stack then moves its submodule to the tag. Both halves are below.

## 1. In this repository

1. **Edit the pin** in `pins.json`: version, tag or ref, URL parts and hash. Image libraries are
   `image_deps.packages` entries (`name`, `version`, `repository`, `ref`, `sha512`); the other
   libraries have a section each (`openusd`, `materialx`, `onetbb`, `oidn`, `mdl_sdk`, ...). A source
   built from a git checkout (OpenUSD, OpenSubdiv, MaterialX, the MDL SDK, DXC) also pins the
   40-digit `commit` the tag points to (`git ls-remote <url> <tag>`; for an annotated tag take the
   peeled `^{}` line).

   ```diff
   -      { "name": "libpng", "version": "1.6.59", "repository": "pnggroup/libpng", "ref": "v1.6.59",
   -        "sha512": "2d75..." },
   +      { "name": "libpng", "version": "1.6.60", "repository": "pnggroup/libpng", "ref": "v1.6.60",
   +        "sha512": "<new digest>" },
   ```

2. **Compute the hash** of the exact archive the build downloads, never of a re-packed copy:

   ```
   python build.py hash https://github.com/pnggroup/libpng/archive/v1.6.60.tar.gz
   ```

   That prints the SHA-512 (`--alg sha256` where the pin is SHA-256). Manual equivalents:
   `sha512sum`, `shasum -a 512`, `Get-FileHash -Algorithm SHA512`. GitHub's generated tag archives are
   used as published; the release mirrors them in the `sources` asset in case they change.
3. **Licences**: a new package needs an entry in `pins.json` `licenses`, its licence and notice
   files under `share/licenses/<name>/` in its group, and (for a new library) a line in
   [docs/layout.md](layout.md). Check it is allowed to be redistributed and not on the forbidden list.
   A new macOS or Windows Python needs `python_licences` from the same tags: its archive has no texts for the
   libraries inside it. Packaging fails when one is missing.
4. **Bump `stack`** in `pins.json`. Any change is a new number: a version, a flag, a toolchain, a fix-up.
5. `python build.py validate-pins` and `python -m unittest discover -s tests/unit` (with
   `PYTHONPATH=.`) must pass. Open a pull request: CI checks the pins, the unit tests and the
   workflows. A run of CI started by hand on the branch builds every group on every platform with the
   caches, extracts each profile with `consume/fetch_deps.py`, scans the prefixes and builds the consumer
   project. Run one group locally with `python build.py build --platform ... --group ...`.
6. After merge, CI on `main` builds and tests the commit again and attests its archives. A release needs a
   green run of CI on `main` for the exact commit whose artifacts have not expired (14 days); run CI on
   `main` by hand otherwise. Running it with the cache switched off checks that everything still builds
   from scratch (the monthly run does the same).
7. **Tag and release.** A maintainer listed in `.github/TAGGERS` signs and pushes the tag on that commit:
   `git tag -s stack-<N> <commit> -m "stack-<N>"` then `git push origin stack-<N>`. The tag name must be
   `stack-` plus `pins.json`'s `stack`. The release workflow checks the tag (annotated, signature
   verified by GitHub, on `main`), takes the archives of that CI run after checking their attestations
   (signed by `build-platform.yml` on `main` at the commit), assembles manifest, `SHA256SUMS` and SBOM, runs the profile tests on clean runners, attests every asset and
   puts them into a draft release. A maintainer approves the `release` environment; the publish job
   re-hashes the draft's assets, checks their attestations and publishes. The release is immutable.

The release title lists the headline versions (`python package.py title`).

## 2. In a project that uses the stack

1. Move the submodule to the new tag and stage it:

   ```
   git -C <submodule> fetch origin tag stack-<N>
   git -C <submodule> checkout stack-<N>
   ```

2. Regenerate the lock, which also downloads and verifies the release manifest:

   ```
   python <submodule>/consume/fetch_deps.py --profile full --update-lock <lock file>
   ```

3. Update what depends on versions in the project itself (minimum versions, data digests, docs), run
   its tests against the new prefix and compare outputs with the previous stack, then commit the
   submodule pointer and the lock together.
4. To try a candidate before it is tagged, check out its commit in the submodule and use
   `fetch_deps.py --run <CI run id>` (needs the `gh` CLI): it downloads the run's archives for your
   platform and assembles them as the release does. Do not merge such a change until the submodule points at a published tag.

## Verifying a release

```
gh attestation verify <file> --repo <owner>/prism-rt-deps \
    --signer-workflow <owner>/prism-rt-deps/.github/workflows/release.yml
gh release verify-asset stack-<N> <file>
python package.py verify --dir <folder with all assets>
```

## A bad release

A published release is never edited or deleted. Mark it in its notes (`do not use, see stack-<N+1>`)
and publish the fix as the next number. Consumers move their submodule back to the previous tag or
forward to the fix. A draft that fails is deleted; its tag number is not reused once a tag was pushed.

## Adding a group, a platform or a library

- Library: a pin section (or an `image_deps` entry in build order) with URL parts and a hash, a
  licence entry, a recipe step in `deps_lib/recipes.py` (and its pin in the unit that runs the step), a
  line in `iter_sources` if it downloads
  something new, and a use of it in the consumer project.
- Group: an entry in `pins.json` `groups`, its recipes on every platform (steps, and units: each unit's
  pins, scripts and links make its CI cache key), and its profiles.
- Platform: `pins.json` `platforms`, a recipe table, a script folder, a runner in the workflows.
- Raise `schema` (manifest, group description) only for changes consumers must notice.

## Security fixes

A fix for a bundled library (CPython, zlib, libpng, libtiff, libwebp, expat, OpenSSL inside a
Python build, and the others) is a new stack revision made the same way. Watch the advisories of
the pinned versions.
