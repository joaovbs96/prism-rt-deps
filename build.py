#!/usr/bin/env python3
"""Builds one group of the dependency stack and packages it.

  python build.py validate-pins
  python build.py hash <url> [--alg sha512]          hash an upstream archive for pins.json
  python build.py plan  --platform P --group G       print the steps
  python build.py cache-key --platform P --group G   the CI cache key of a group
  python build.py cache-paths --platform P --group G the build-root paths its CI cache holds
  python build.py build --platform P --group G --work DIR --root DIR --out DIR [--jobs N] [--epoch S]
                        [--no-retry] [--strict-licences] [--no-package]
  python build.py package --platform P --group G --work DIR --root DIR --out DIR [--epoch S]
                        [--strict-licences]

`build` runs the group's scripts (scripts/<os>/) into --root, which must already hold the component
prefixes of the groups this one links (the previous job's build root), then stages and archives only
what the group added (deps_lib/group.py). A failing step is retried once and the retry is logged.
`package` does only the second half, on a build root restored from the CI cache.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from deps_lib import download, group, pins as pinlib, recipes  # noqa: E402


def log_retry(message: str) -> None:
    print(f"::warning::{message}", flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"- {message}\n")


def run_step(step: dict, retry: bool, runner=subprocess.run, sleep=time.sleep) -> int:
    """Runs one expanded step; one retry (after a short pause) when it fails. Returns the retries used."""
    env = {**os.environ, **step["env"]}
    attempts = 2 if retry else 1
    for attempt in range(1, attempts + 1):
        print("+ " + " ".join(step["argv"]), flush=True)
        result = runner(step["argv"], env=env)
        if result.returncode == 0:
            return attempt - 1
        if attempt < attempts:
            log_retry(f"build step failed with exit code {result.returncode}, retrying once: {step['argv'][1] if len(step['argv']) > 1 else step['argv'][0]}")
            sleep(30)
    raise SystemExit(f"step failed after {attempts} attempt(s): {' '.join(step['argv'])}")


def cmd_build(args, pins: dict) -> int:
    platform, grp = args.platform, args.group
    work, root, out = Path(args.work).resolve(), Path(args.root).resolve(), Path(args.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    ctx = recipes.make_context(pins, platform, work, root, args.jobs, REPO)
    retries = 0
    for spec in recipes.raw_steps(platform, grp):
        retries += run_step(recipes.expand_step(spec, ctx), not args.no_retry)
    print(f"{platform}/{grp}: {retries} retried step(s)")
    if args.no_package:
        recipes.resolve_components(platform, grp, root)  # fails when a component is missing
        return 0
    return cmd_package(args, pins)


def cmd_package(args, pins: dict) -> int:
    platform, grp = args.platform, args.group
    work, root, out = Path(args.work).resolve(), Path(args.root).resolve(), Path(args.out).resolve()
    components = recipes.resolve_components(platform, grp, root) if recipes.RECIPES[platform][grp]["components"] else []
    record = group.package_group(pins, platform, grp, components, root, [work], out, args.epoch,
                                 strict_licences=args.strict_licences)
    print(f"{record['file']}: {record['size']} bytes, sha256 {record['sha256']}")
    return 0


def cmd_plan(args, pins: dict) -> int:
    ctx = recipes.make_context(pins, args.platform, Path(args.work), Path(args.root), args.jobs, REPO)
    for spec in recipes.raw_steps(args.platform, args.group):
        try:
            step = recipes.expand_step(spec, ctx)
        except FileNotFoundError:
            step = spec  # globs resolve once the earlier steps have run
        print(" ".join(step["argv"]))
    return 0


def cmd_cache_key(args, pins: dict) -> int:
    print(f"deps-{args.platform}-{args.group}-{recipes.cache_key(pins, args.platform, args.group, REPO)}")
    return 0


def cmd_cache_paths(args, _pins) -> int:
    print("\n".join(recipes.cache_paths(args.platform, args.group)))
    return 0


def cmd_hash(args, _pins) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        path = download.download(args.url, Path(tmp) / "download")
        print(download.hash_file(path, args.alg))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate-pins")
    h = sub.add_parser("hash"); h.add_argument("url"); h.add_argument("--alg", default="sha512")
    for name in ("cache-key", "cache-paths"):
        k = sub.add_parser(name)
        k.add_argument("--platform", required=True, choices=sorted(recipes.RECIPES))
        k.add_argument("--group", required=True)
    for name in ("plan", "build", "package"):
        s = sub.add_parser(name)
        s.add_argument("--platform", required=True, choices=sorted(recipes.RECIPES))
        s.add_argument("--group", required=True)
        s.add_argument("--work", default="build/work")
        s.add_argument("--root", default="build/root")
        s.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
        if name in ("build", "package"):
            s.add_argument("--out", default="build/out")
            s.add_argument("--epoch", type=int, default=int(os.environ.get("SOURCE_DATE_EPOCH", "0")))
            s.add_argument("--strict-licences", action="store_true")
        if name == "build":
            s.add_argument("--no-retry", action="store_true")
            s.add_argument("--no-package", action="store_true", help="run the steps only (CI packages separately)")
    args = parser.parse_args(argv)
    pins = pinlib.load_pins()
    if args.command == "validate-pins":
        errors = pinlib.validate_pins(pins)
        for e in errors:
            print(f"pins.json: {e}", file=sys.stderr)
        print("pins.json is consistent" if not errors else f"{len(errors)} problem(s)")
        return 1 if errors else 0
    return {"build": cmd_build, "package": cmd_package, "plan": cmd_plan, "hash": cmd_hash, "cache-key": cmd_cache_key,
            "cache-paths": cmd_cache_paths}[args.command](args, pins)


if __name__ == "__main__":
    sys.exit(main())
