#!/usr/bin/env python3
"""Builds one group of the dependency stack and packages it.

  python build.py validate-pins
  python build.py hash <url> [--alg sha512]          hash an upstream archive for pins.json
  python build.py plan  --platform P --group G [--unit U]   print the steps
  python build.py cache-plan --platform P --group G   the CI cache entries of a group's units (as step outputs)
  python build.py build --platform P --group G --work DIR --root DIR --out DIR [--jobs N] [--epoch S]
                        [--no-retry] [--strict-licences] [--no-package] [--unit U]
  python build.py package --platform P --group G --work DIR --root DIR --out DIR [--epoch S]
                        [--strict-licences]

`build` runs the group's scripts (scripts/<os>/) into --root, which must already hold the component
prefixes of the groups this one links (the previous job's build root), then stages and archives only
what the group added (deps_lib/group.py). A failing step is retried once and the retry is logged.
`--unit` runs only the steps of one unit (deps_lib/recipes.py) and does not package; CI builds and
caches a group unit by unit. `package` does only the second half, on a build root restored from the CI
cache.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from deps_lib import download, group, pins as pinlib, recipes, steps  # noqa: E402


def cmd_build(args, pins: dict) -> int:
    platform, grp = args.platform, args.group
    work, root, out = Path(args.work).resolve(), Path(args.root).resolve(), Path(args.out).resolve()
    work.mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    ctx = steps.make_context(pins, platform, work, root, args.jobs, REPO)
    retries = 0
    for spec in recipes.unit_steps(platform, grp, args.unit) if args.unit else recipes.raw_steps(platform, grp):
        retries += steps.run_step(steps.expand_step(spec, ctx), not args.no_retry)
    print(f"{platform}/{grp}{'/' + args.unit if args.unit else ''}: {retries} retried step(s)")
    if args.unit:
        recipes.resolve_outputs(platform, grp, args.unit, root, work)  # fails when an output is missing
        return 0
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
    ctx = steps.make_context(pins, args.platform, Path(args.work), Path(args.root), args.jobs, REPO)
    specs = recipes.unit_steps(args.platform, args.group, args.unit) if args.unit else recipes.raw_steps(args.platform, args.group)
    for spec in specs:
        try:
            step = steps.expand_step(spec, ctx)
        except FileNotFoundError:
            step = spec  # globs resolve once the earlier steps have run
        print(" ".join(step["argv"]))
    return 0


def cmd_cache_plan(args, pins: dict) -> int:
    """Lines for $GITHUB_OUTPUT: units, u<i>_name, u<i>_key, u<i>_paths, and base_units, b<i>_key, b<i>_paths."""
    plan = recipes.cache_plan(pins, args.platform, args.group, REPO)
    for prefix, count, entries in (("u", "units", plan["units"]), ("b", "base_units", plan["base"])):
        print(f"{count}={len(entries)}")
        for i, entry in enumerate(entries, 1):
            if prefix == "u":
                print(f"u{i}_name={entry['name']}")
            print(f"{prefix}{i}_key={entry['key']}")
            print(f"{prefix}{i}_paths<<EOF\n" + "\n".join(entry["paths"]) + "\nEOF")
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
    k = sub.add_parser("cache-plan")
    k.add_argument("--platform", required=True, choices=sorted(recipes.RECIPES))
    k.add_argument("--group", required=True)
    for name in ("plan", "build", "package"):
        s = sub.add_parser(name)
        s.add_argument("--platform", required=True, choices=sorted(recipes.RECIPES))
        s.add_argument("--group", required=True)
        s.add_argument("--work", default="build/work")
        s.add_argument("--root", default="build/root")
        s.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
        if name in ("plan", "build"):
            s.add_argument("--unit", help="only the steps of this unit")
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
    return {"build": cmd_build, "package": cmd_package, "plan": cmd_plan, "hash": cmd_hash,
            "cache-plan": cmd_cache_plan}[args.command](args, pins)


if __name__ == "__main__":
    sys.exit(main())
