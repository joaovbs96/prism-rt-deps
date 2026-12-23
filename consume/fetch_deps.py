#!/usr/bin/env python3
"""Fetches, verifies and extracts a stack of prebuilt dependencies for a profile (standard library only).

  python fetch_deps.py --profile full --lock tools/deps.lock.json    the normal use
  python fetch_deps.py --profile wheel --update-lock tools/deps.lock.json
        trust on first use: records the manifest the release serves now; review the diff of the lock
  python fetch_deps.py --profile full --no-lock       no lock: only detects corruption, not a
        replaced release (bootstrapping and the deps repository's own CI)
  python fetch_deps.py --profile full --assets-dir DIR --manifest DIR/manifest.json     offline
  python fetch_deps.py --profile full --run 123456789   trial of a CI run (needs the gh CLI)
  python fetch_deps.py --profile full --print-env       print the prefix of a completed extraction

The stack number comes from pins.json next to this folder's parent (the repository, or a project's
submodule of it). The release `stack-<N>` of the repository named there provides manifest.json and the
archives. Steps: read the manifest and check it against the lock (stack, commit, manifest SHA-256) and
against the checkout's commit; pick the platform's profile; download each asset into a
content-addressed store with retries and check its SHA-256; extract into a temporary folder with
tarfile's `data` filter, refusing overlaps between groups; replace the prefix token in the text files
the groups list with the final prefix; write the manifest into the prefix, `prism-deps.cmake` (a CMake
initial-cache file for `cmake -C`) and a `.complete` stamp; move the folder into place.

Exit codes: 0 done, 1 verification or extraction failed, 2 usage.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import platform as platform_module
import random
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "https://github.com/{repository}/releases/download/{stack}"


class FetchError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_platform() -> str:
    machine = platform_module.machine().lower()
    arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    system = {"win32": "windows", "linux": "linux", "darwin": "macos"}.get(sys.platform, sys.platform)
    return f"{system}-{arch}"


def default_cache_dir() -> Path:
    if os.environ.get("PRISM_DEPS_DIR"):
        return Path(os.environ["PRISM_DEPS_DIR"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PrismRT" / "deps"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "PrismRT" / "deps"
    return Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "prismrt" / "deps"


def http_get(url: str, dest: Path, *, attempts: int = 5, base_delay: float = 2.0, timeout: float = 60.0,
             expected_sha256: str | None = None, expected_size: int | None = None,
             sleep=time.sleep, opener=None, log=print) -> None:
    """Downloads url to dest with resume, exponential backoff with jitter, and a digest check before the
    file is moved into place."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            offset = part.stat().st_size if part.exists() else 0
            request = urllib.request.Request(url, headers={"User-Agent": "prism-rt-deps-fetch"})
            if offset:
                request.add_header("Range", f"bytes={offset}-")
            response = (opener or urllib.request.urlopen)(request, timeout=timeout)
            if offset and getattr(response, "status", 200) != 206:
                offset = 0
            with response, open(part, "ab" if offset else "wb") as out:
                shutil.copyfileobj(response, out, 1 << 20)
            size = part.stat().st_size
            if expected_size is not None and size < expected_size:
                raise FetchError(f"{url}: got {size} of {expected_size} bytes (kept; the next attempt resumes)")
            if expected_size is not None and size > expected_size:
                part.unlink(missing_ok=True)
                raise FetchError(f"{url}: {size} bytes, the manifest says {expected_size}")
            if expected_sha256 is not None and sha256_file(part) != expected_sha256.lower():
                part.unlink(missing_ok=True)
                raise FetchError(f"{url}: SHA-256 differs from the manifest")
            os.replace(part, dest)
            return
        except urllib.error.HTTPError as error:
            last = error
            if error.code == 416:
                part.unlink(missing_ok=True)
            elif error.code in (400, 401, 403, 404, 410):
                raise FetchError(f"{url}: HTTP {error.code}") from error
        except (urllib.error.URLError, OSError, FetchError, TimeoutError, http.client.HTTPException) as error:
            last = error
        if attempt < attempts:
            delay = min(60.0, base_delay * 2 ** (attempt - 1)) * (0.5 + random.random() / 2)
            log(f"download of {url} failed ({last}); attempt {attempt} of {attempts}, retrying in {delay:.1f}s")
            sleep(delay)
    raise FetchError(f"{url}: gave up after {attempts} attempts: {last}")


def checkout_commit(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


@contextlib.contextmanager
def cache_lock(cache: Path, timeout: float = 3600.0, sleep=time.sleep, stale: float = 7200.0):
    """One fetch at a time per cache folder (an exclusive lock file; a lock older than `stale` seconds is left by a dead process)."""
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / ".fetch.lock"
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > stale:
                    path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            if time.time() > deadline:
                raise FetchError(f"{path} is held by another fetch; remove it if that process is gone")
            sleep(1.0)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def prefix_intact(prefix: Path, manifest_sha256: str) -> bool:
    """A complete extraction of this manifest whose files are all still there (sizes are not re-hashed)."""
    stamp = prefix / ".complete"
    if not stamp.exists() or stamp.read_text(encoding="utf-8").strip() != manifest_sha256:
        return False
    descriptions = [p for p in (prefix / "share" / "prism-rt-deps").glob("*.json") if p.name != "manifest.json"]
    if not descriptions:
        return False
    for path in descriptions:
        for rel in json.loads(path.read_text(encoding="utf-8"))["files"]:
            if not (prefix / rel).exists() and not (prefix / rel).is_symlink():
                return False
    return True


def check_lock(manifest_bytes: bytes, manifest: dict, lock: dict) -> None:
    got = hashlib.sha256(manifest_bytes).hexdigest()
    if lock.get("manifest_sha256") != got:
        raise FetchError(f"manifest.json hashes to {got}, the lock says {lock.get('manifest_sha256')}")
    if lock.get("stack") != manifest.get("stack"):
        raise FetchError(f"the lock is for {lock.get('stack')}, the manifest is {manifest.get('stack')}")
    if lock.get("commit") != manifest.get("commit"):
        raise FetchError("the lock's commit differs from the manifest's")


def write_lock(path: Path, manifest_bytes: bytes, manifest: dict, repository: str) -> None:
    doc = {"schema": 1, "repository": repository, "stack": manifest["stack"], "commit": manifest["commit"],
           "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest()}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")


def resolve_groups(manifest: dict, platform: str, profile: str) -> list[str]:
    info = manifest["platforms"].get(platform)
    if info is None:
        raise FetchError(f"the release has no {platform} assets")
    if profile not in info["profiles"]:
        raise FetchError(f"unknown profile {profile}; the release has {', '.join(sorted(info['profiles']))}")
    groups = info["profiles"][profile]
    assets = info["assets"]
    for group in groups:
        if group not in assets:
            raise FetchError(f"{platform}: group {group} of profile {profile} has no asset")
        for linked in assets[group]["links"]:
            if linked not in groups:
                raise FetchError(f"{group} links {linked}, which the profile lacks")
        for other in assets[group]["conflicts"]:
            if other in groups:
                raise FetchError(f"{group} conflicts with {other} in one profile")
    return groups


def cmake_cache_file(prefix: Path, groups: list[str], manifest: dict, platform: str,
                     existing: Path | None = None) -> str:
    """The initial-cache file: the variables a consumer of the prefix sets. `existing` is where the
    files are while the prefix is still being assembled."""
    p = prefix.as_posix()
    lines = ["# Generated by fetch_deps.py. Use: cmake -C <this file> ...",
             f'set(PRISM_DEPS_PREFIX "{p}" CACHE PATH "")',
             f'set(PRISM_DEPS_STACK "{manifest["stack"]}" CACHE STRING "")',
             f'set(CMAKE_PREFIX_PATH "{p}" CACHE STRING "")',
             f'set(PRISM_IMAGE_DEPS_PREFIX "{p}" CACHE PATH "")',
             f'set(PRISM_IMAGE_DEPS_BIN "{p}/bin" CACHE PATH "")']
    if "mdl" in groups:
        lines.append(f'set(MDL_SDK_DIR "{p}" CACHE PATH "")')
    if "usd-py312" in groups or "usd-nopy" in groups:
        lines.append(f'set(PRISM_MATERIALX_LIBRARY_PATH "{p}/libraries" CACHE PATH "")')
    if "usd-py312" in groups:
        # Windows: the interpreter and its Lib are in a folder of their own.
        python = f"{p}/python" if platform.startswith("windows") else p
        lines.append(f'set(PRISM_DEPS_PYTHON_ROOT "{python}" CACHE PATH "")')
        if platform.startswith("windows"):
            # pxrConfig.cmake looks for Python's headers and library alone, which may find an installed one.
            lines.append(f'set(Python3_ROOT_DIR "{python}" CACHE PATH "")')
    if "tools" in groups and ((existing or prefix) / "bin" / ("dxc.exe" if platform.startswith("windows") else "dxc")).exists():
        lines.append(f'set(PRISM_DXC "{p}/bin/dxc" CACHE FILEPATH "")')
    return "\n".join(lines) + "\n"


def extract_groups(groups: list[str], archives: dict[str, Path], target: Path, final: Path, token: str) -> dict:
    """Extracts into target, refusing overlaps; replaces the token with `final` in the listed text files."""
    seen: set[str] = set()
    descriptions: dict[str, dict] = {}
    for group in groups:
        with tarfile.open(archives[group], "r:xz") as tar:
            members = tar.getmembers()
            names = [m.name for m in members]
            for name in names:
                if name in seen:
                    raise FetchError(f"{archives[group].name}: {name} is already in the prefix (groups overlap)")
            seen.update(names)
            tar.extractall(target, members=members, filter="data")
        descriptions[group] = json.loads((target / "share" / "prism-rt-deps" / f"{group}.json").read_text(encoding="utf-8"))
        expected = set(descriptions[group]["files"]) | {f"share/prism-rt-deps/{group}.json"}
        extra, lacking = set(names) - expected, expected - set(names)
        if extra or lacking:
            raise FetchError(f"{group}: the archive and its own file list differ ({len(extra)} extra, {len(lacking)} missing)")
    value = final.as_posix().encode()
    root = target.resolve()
    for group, doc in descriptions.items():
        for rel in doc["text_fixups"]:
            path = target / rel
            if not path.resolve().is_relative_to(root) or rel not in set(doc["files"]):
                raise FetchError(f"{group}: text fix-up path {rel} is outside the prefix or not a file of the group")
            data = path.read_bytes()
            path.write_bytes(data.replace(token.encode(), value))
    return descriptions


def fetch(*, profile: str, repo_root: Path = REPO_ROOT, cache_dir: Path | None = None, lock: Path | None = None,
          update_lock: Path | None = None, manifest_path: Path | None = None, assets_dir: Path | None = None,
          base_url: str | None = None, platform: str | None = None, verify_attestations: bool = False,
          check_git: bool = True, no_lock: bool = False, log=print, opener=None, sleep=time.sleep) -> Path:
    pins = json.loads((repo_root / "pins.json").read_text(encoding="utf-8"))
    stack = f"stack-{pins['stack']}"
    repository = pins["repository"]
    platform = platform or detect_platform()
    base = (base_url or os.environ.get("PRISM_DEPS_BASE_URL") or DEFAULT_BASE).format(repository=repository, stack=stack).rstrip("/")
    cache = (cache_dir or default_cache_dir()).resolve()
    store = cache / "downloads"
    if lock is None and update_lock is None and not no_lock:
        raise FetchError("no lock file: pass --lock <file> (a project's tools/deps.lock.json), --update-lock <file> "
                         "to record the current release, or --no-lock to accept the manifest as downloaded")
    prefix = cache / f"{stack}-{platform}-{profile}"
    with cache_lock(cache, sleep=sleep):
        # An extraction that matches the lock needs no network at all.
        if lock is not None and update_lock is None:
            doc = json.loads(Path(lock).read_text(encoding="utf-8"))
            if doc.get("stack") == stack and prefix_intact(prefix, doc.get("manifest_sha256", "")):
                log(f"{prefix} is complete and matches the lock")
                return prefix
        return _fetch_locked(profile, repo_root, cache, store, prefix, stack, repository, platform, base, lock,
                             update_lock, manifest_path, assets_dir, verify_attestations, check_git, log, opener, sleep)


def _fetch_locked(profile, repo_root, cache, store, prefix, stack, repository, platform, base, lock, update_lock,
                  manifest_path, assets_dir, verify_attestations, check_git, log, opener, sleep) -> Path:
    # 1. the manifest
    if manifest_path is not None:
        manifest_bytes = Path(manifest_path).read_bytes()
    else:
        local = store / f"manifest-{stack}.json"
        http_get(f"{base}/manifest.json", local, opener=opener, sleep=sleep, log=log)
        manifest_bytes = local.read_bytes()
        local.unlink()  # never trusted from the cache: the lock decides
    manifest = json.loads(manifest_bytes)
    if manifest.get("stack") != stack:
        raise FetchError(f"pins.json is {stack}, the manifest is {manifest.get('stack')}")
    if update_lock is not None:
        write_lock(update_lock, manifest_bytes, manifest, repository)
        log(f"wrote {update_lock}")
    elif lock is not None:
        check_lock(manifest_bytes, manifest, json.loads(Path(lock).read_text(encoding="utf-8")))
    else:
        log("warning: --no-lock: the manifest is trusted as downloaded (corruption is detected, a replaced release is not)")
    if check_git:
        head = checkout_commit(repo_root)
        if head and head != manifest["commit"]:
            raise FetchError(f"the checkout is at {head}, the release {stack} was built from {manifest['commit']}")

    # 2. which assets
    groups = resolve_groups(manifest, platform, profile)
    assets = manifest["platforms"][platform]["assets"]
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    if len(str(prefix)) + 120 > 240 and platform.startswith("windows"):
        log(f"warning: {prefix} is long; deep OpenUSD plugin paths may exceed MAX_PATH (set PRISM_DEPS_DIR to a short folder)")
    if prefix_intact(prefix, manifest_hash):
        log(f"{prefix} is already extracted")
        return prefix

    # 3. download and verify
    archives: dict[str, Path] = {}
    for group in groups:
        asset = assets[group]
        stored = store / asset["sha256"]
        if stored.exists() and sha256_file(stored) == asset["sha256"]:
            pass
        elif assets_dir is not None:
            source = Path(assets_dir) / asset["file"]
            if not source.exists() or sha256_file(source) != asset["sha256"]:
                raise FetchError(f"{source}: missing or SHA-256 differs from the manifest")
            store.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, stored)
        else:
            http_get(f"{base}/{asset['file']}", stored, expected_sha256=asset["sha256"], expected_size=asset["size"],
                     opener=opener, sleep=sleep, log=log)
        if verify_attestations:
            verify_attestation(stored, repository, stack)
        archives[group] = stored

    # 4. extract next to the target, then move into place
    tmp = prefix.with_name(f"{prefix.name}.tmp-{os.getpid()}")
    if tmp.exists():
        shutil.rmtree(tmp)
    descriptions = extract_groups(groups, archives, tmp, prefix, manifest["prefix_token"])
    for group, doc in descriptions.items():
        a = assets[group]
        listed = sorted(doc["files"] + [f"share/prism-rt-deps/{group}.json"])
        if len(listed) != a["file_count"] or hashlib.sha256("\n".join(listed).encode()).hexdigest() != a["file_list_sha256"]:
            raise FetchError(f"{group}: the file list inside the archive differs from the manifest")
    (tmp / "share" / "prism-rt-deps" / "manifest.json").write_bytes(manifest_bytes)
    (tmp / "prism-deps.cmake").write_text(cmake_cache_file(prefix, groups, manifest, platform, tmp), encoding="utf-8", newline="\n")
    (tmp / ".complete").write_text(manifest_hash + "\n", encoding="utf-8")
    if prefix.exists():
        shutil.rmtree(prefix)
    os.replace(tmp, prefix)
    log(f"extracted {profile} of {stack} for {platform} into {prefix}")
    return prefix


def verify_attestation(path: Path, repository: str, stack: str) -> None:
    gh = shutil.which("gh")
    if not gh:
        raise FetchError("--verify-attestations needs the gh CLI, which was not found")
    result = subprocess.run([gh, "attestation", "verify", str(path), "--repo", repository,
                             "--signer-workflow", f"{repository}/.github/workflows/release.yml"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise FetchError(f"attestation of {path.name} does not verify:\n{result.stderr.strip()}")


def fetch_run(run_id: str, repo_root: Path, cache: Path, platform: str) -> tuple[Path, Path]:
    """Downloads a CI run's archives for one platform (needs gh) and assembles them as the release job
    does; returns (assets dir, manifest). The checkout must be the run's: it names the stack."""
    pins = json.loads((repo_root / "pins.json").read_text(encoding="utf-8"))
    gh = shutil.which("gh")
    if not gh:
        raise FetchError("--run needs the gh CLI")
    target = cache / "runs" / f"{run_id}-{platform}"
    if target.exists():
        shutil.rmtree(target)
    commit = subprocess.run([gh, "run", "view", run_id, "--repo", pins["repository"], "--json", "headSha",
                             "--jq", ".headSha"], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run([gh, "run", "download", run_id, "--repo", pins["repository"], "--name", f"platform-{platform}",
                    "--dir", str(target / "candidate" / platform)], check=True)
    subprocess.run([sys.executable, str(repo_root / "package.py"), "release", "--in", str(target / "candidate"),
                    "--out", str(target / "release"), "--commit", commit], check=True)
    return target / "release", target / "release" / "manifest.json"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default="full")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="the checkout holding pins.json")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--lock", type=Path, help="tools/deps.lock.json of the consumer")
    parser.add_argument("--update-lock", type=Path, metavar="FILE",
                        help="write the lock for the downloaded manifest (trust on first use)")
    parser.add_argument("--no-lock", action="store_true", help="accept the manifest without a lock (bootstrapping)")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--assets-dir", type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--platform")
    parser.add_argument("--run")
    parser.add_argument("--verify-attestations", action="store_true")
    parser.add_argument("--no-git-check", action="store_true")
    parser.add_argument("--print-env", action="store_true")
    args = parser.parse_args(argv)
    cache = args.cache_dir or default_cache_dir()
    try:
        if args.print_env:
            pins = json.loads((args.repo_root / "pins.json").read_text(encoding="utf-8"))
            prefix = cache / f"stack-{pins['stack']}-{args.platform or detect_platform()}-{args.profile}"
            if not (prefix / ".complete").exists():
                print(f"{prefix} is not extracted; run without --print-env", file=sys.stderr)
                return 1
            print(prefix)
            return 0
        manifest_path, assets_dir = args.manifest, args.assets_dir
        if args.run:
            assets_dir, manifest_path = fetch_run(args.run, args.repo_root, cache, args.platform or detect_platform())
        prefix = fetch(profile=args.profile, repo_root=args.repo_root, cache_dir=cache, lock=args.lock,
                       update_lock=args.update_lock, manifest_path=manifest_path, assets_dir=assets_dir,
                       base_url=args.base_url, platform=args.platform, verify_attestations=args.verify_attestations,
                       check_git=not (args.no_git_check or args.run), no_lock=args.no_lock or bool(args.run))
    except FetchError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(prefix)
    return 0


if __name__ == "__main__":
    sys.exit(main())
