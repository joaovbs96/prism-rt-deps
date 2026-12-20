"""Runs a group's steps: placeholder expansion and the process runner. Everything here can change what a
build produces, so this module is part of every CI cache key (deps_lib/recipes.py cache_key).

Placeholders:
  {scripts}        the platform's script folder      {work}   a work folder (one per run)
  {unix}           scripts/unix                       {root}   the build root the scripts install into
  {jobs}           parallel jobs                      {glob:<pattern>}   the one match of a pattern
                   (relative patterns are under {root}, absolute ones are taken as they are)
  {pin:<a.b.c>}    a value of pins.json               {pip_requirements}  the pinned pip modules
"""
from __future__ import annotations

import glob as globmod
import os
import re
import subprocess
import time
from pathlib import Path

SCRIPT_DIRS = {"linux-x86_64": "linux", "macos-arm64": "macos", "windows-x86_64": "windows"}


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


def expand_step(spec: dict, ctx: dict) -> dict:
    """Expands one step right before it runs (globs need the earlier steps' output)."""
    return {"argv": [out for a in spec["argv"] for out in expand(a, ctx)],
            "env": {k: expand(v, ctx)[0] for k, v in spec.get("env", {}).items()}}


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
