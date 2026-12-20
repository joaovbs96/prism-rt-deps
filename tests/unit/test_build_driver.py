import os
import unittest
from types import SimpleNamespace

from _fake import ROOT  # noqa: F401
import build
from deps_lib import steps


def copy_repo(dest):
    """The files cache keys read, copied so a test can edit them."""
    import shutil
    for part in ("scripts", "deps_lib", "ci"):
        shutil.copytree(build.REPO / part, dest / part, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(build.REPO / "build.py", dest)
    return dest


def all_keys(pins, repo):
    from deps_lib import recipes
    return {(p, g): recipes.cache_key(pins, p, g, repo) for p in recipes.RECIPES for g in pins["groups"]
            if "todo" not in recipes.RECIPES[p][g]}


class RetryTest(unittest.TestCase):
    def test_one_retry_is_logged(self):
        calls, logged = [], []
        results = iter([1, 0])

        def runner(argv, env):
            calls.append(argv)
            return SimpleNamespace(returncode=next(results))
        original = steps.log_retry
        steps.log_retry = logged.append
        try:
            retries = steps.run_step({"argv": ["x", "y"], "env": {}}, True, runner=runner, sleep=lambda *_: None)
        finally:
            steps.log_retry = original
        self.assertEqual((retries, len(calls), len(logged)), (1, 2, 1))

    def test_second_failure_fails_the_step(self):
        original = steps.log_retry
        steps.log_retry = lambda m: None
        try:
            with self.assertRaises(SystemExit):
                steps.run_step({"argv": ["x"], "env": {}}, True, runner=lambda a, env: SimpleNamespace(returncode=3),
                               sleep=lambda *_: None)
            calls = []
            with self.assertRaises(SystemExit):
                steps.run_step({"argv": ["x"], "env": {}}, False, runner=lambda a, env: calls.append(1) or SimpleNamespace(returncode=3))
            self.assertEqual(len(calls), 1)
        finally:
            steps.log_retry = original

    def test_cache_key_follows_pins_and_links(self):
        import copy
        from deps_lib import pins as pinlib, recipes
        pins = pinlib.load_pins()
        base = recipes.cache_key(pins, "linux-x86_64", "base", build.REPO)
        mdl = recipes.cache_key(pins, "linux-x86_64", "mdl", build.REPO)
        changed = copy.deepcopy(pins)
        changed["image_deps"]["packages"][0]["version"] = "9.9.9"
        self.assertNotEqual(base, recipes.cache_key(changed, "linux-x86_64", "base", build.REPO))
        self.assertNotEqual(mdl, recipes.cache_key(changed, "linux-x86_64", "mdl", build.REPO))  # links base
        tools_before = recipes.cache_key(pins, "linux-x86_64", "tools", build.REPO)
        self.assertEqual(tools_before, recipes.cache_key(changed, "linux-x86_64", "tools", build.REPO))

    def test_failed_group_exits_non_zero(self):
        # The process's exit code, as CI sees it: a failing step, and a group
        # whose steps succeed but whose components are missing.
        import subprocess, sys, tempfile, textwrap
        for steps, components in (([["sh", "-c", "exit 3"]], ["fake-*"]), ([["true"]], ["missing-*"])):
            with tempfile.TemporaryDirectory() as tmp:
                driver = textwrap.dedent(f"""
                    import sys
                    sys.path.insert(0, {str(build.REPO)!r})
                    import build
                    build.recipes.RECIPES["macos-arm64"]["fake"] = {{"steps": {steps!r}, "components": {components!r}}}
                    sys.exit(build.main(["build", "--platform", "macos-arm64", "--group", "fake", "--work", {tmp + "/w"!r},
                                         "--root", {tmp + "/r"!r}, "--out", {tmp + "/o"!r}, "--no-retry"]))
                    """)
                result = subprocess.run([sys.executable, "-I", "-c", driver], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, f"{steps}: {result.stdout}{result.stderr}")

    def test_package_after_restore_matches_one_pass(self):
        # CI caches the installed tree and packages after restoring it: the archive must not depend on
        # file times or on whether the steps ran in the same process.
        import shutil, sys, tempfile
        from pathlib import Path
        script = ("import os, sys; p = os.path.join(sys.argv[1], 'spirv-cross-1'); "
                  "os.makedirs(p + '/lib/cmake', exist_ok=True); os.makedirs(p + '/bin', exist_ok=True); "
                  "open(p + '/lib/cmake/x.cmake', 'w').write('set(P ' + p.replace(chr(92), '/') + ')'); "
                  "open(p + '/bin/tool', 'w').write('#!/bin/sh'); os.chmod(p + '/bin/tool', 0o755); "
                  "os.makedirs(p + '/share/licenses/spirv-cross', exist_ok=True); "
                  "open(p + '/share/licenses/spirv-cross/LICENSE', 'w').write('l')")
        saved = build.recipes.RECIPES["macos-arm64"]["tools"]
        build.recipes.RECIPES["macos-arm64"]["tools"] = {"steps": [[sys.executable, "-c", script, "{root}"]],
                                                          "components": ["spirv-cross-*"]}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                common = ["--platform", "macos-arm64", "--group", "tools", "--work", str(tmp / "w"),
                          "--root", str(tmp / "r"), "--epoch", "1700000000"]
                self.assertEqual(build.main(["build", *common, "--out", str(tmp / "o1"), "--no-retry"]), 0)
                shutil.rmtree(tmp / "r")
                self.assertEqual(build.main(["build", *common, "--out", str(tmp / "unused"), "--no-retry",
                                             "--no-package"]), 0)
                self.assertFalse((tmp / "unused").exists())
                # a restore: same paths, new file times
                shutil.move(str(tmp / "r"), str(tmp / "saved"))
                shutil.copytree(tmp / "saved", tmp / "r", copy_function=shutil.copy)
                self.assertEqual(build.main(["package", *common, "--out", str(tmp / "o2")]), 0)
                name = "prism-rt-deps-stack-{}-macos-arm64-tools.tar.xz".format(build.pinlib.load_pins()["stack"])
                one = (tmp / "o1" / "macos-arm64" / name).read_bytes()
                self.assertEqual(one, (tmp / "o2" / "macos-arm64" / name).read_bytes())
        finally:
            build.recipes.RECIPES["macos-arm64"]["tools"] = saved

    def test_cache_holds_trees_not_archives(self):
        from deps_lib import recipes
        for platform, groups in recipes.RECIPES.items():
            for group, recipe in groups.items():
                paths = recipes.cache_paths(platform, group)
                self.assertFalse(any(p.startswith("build/out") for p in paths), (platform, group))
                if group != "base":
                    self.assertEqual(paths, [f"build/root/{c}" for c in recipe.get("components", [])])

    def test_packaging_code_is_not_in_the_key(self):
        import copy, shutil, tempfile
        from pathlib import Path
        from deps_lib import pins as pinlib, recipes
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            repo = copy_repo(Path(tmp))
            keys = all_keys(pins, repo)
            for name in ("archive", "manifest", "sbom", "scan", "stage", "relocate", "elf", "group"):
                with open(repo / "deps_lib" / f"{name}.py", "a") as f:
                    f.write("\n# packaging change\n")
            (repo / "package.py").write_text("# packaging change\n")
            changed = copy.deepcopy(pins)
            changed["stack"] += 1
            changed["limits"]["max_asset_bytes"] += 1
            changed["forbidden"]["paths"].append("**/*.foo")
            changed["groups"]["usd-py312"]["exclude"].append("**/foo/**")
            changed["licenses"]["openusd"] = "other"
            changed["platforms"]["macos-arm64"]["unavailable_groups"] = []
            changed["python"]["_comment"] = "a comment"
            self.assertEqual(keys, all_keys(changed, repo))

    def test_a_script_changes_only_the_keys_of_the_groups_that_run_it(self):
        import tempfile
        from pathlib import Path
        from deps_lib import pins as pinlib
        pins = pinlib.load_pins()
        cases = {
            "scripts/linux/build_dxc_linux.sh": {("linux-x86_64", "tools")},
            # links: usd and mdl build on base
            "scripts/linux/build_image_deps_linux.sh": {("linux-x86_64", g) for g in ("base", "usd-py312", "usd-nopy", "mdl")},
            "scripts/linux/build_python_linux.sh": {("linux-x86_64", "usd-py312")},
            "scripts/unix/build_mdl_sdk.sh": {("linux-x86_64", "mdl"), ("macos-arm64", "mdl")},
            "scripts/windows/deps.psm1": {("windows-x86_64", g) for g in ("base", "usd-py312", "mdl")},
            "ci/msvc_env.ps1": {("windows-x86_64", g) for g in ("base", "usd-py312", "mdl", "tools")},
            "deps_lib/steps.py": None,  # everything
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = copy_repo(Path(tmp))
            before = all_keys(pins, repo)
            for rel, expected in cases.items():
                original = (repo / rel).read_bytes()
                (repo / rel).write_bytes(original + b"\n# changed\n")
                after = all_keys(pins, repo)
                (repo / rel).write_bytes(original)
                changed = {k for k in before if before[k] != after[k]}
                self.assertEqual(changed, expected if expected is not None else set(before), rel)

    def test_every_script_is_in_a_key(self):
        from deps_lib import pins as pinlib, recipes
        pins = pinlib.load_pins()
        keyed = set(recipes.SCRIPT_HELPERS)
        for p in recipes.RECIPES:
            for g in pins["groups"]:
                if "todo" not in recipes.RECIPES[p][g]:
                    keyed |= set(recipes.script_files(p, g, build.REPO))
        scripts = {f.relative_to(build.REPO).as_posix() for f in (build.REPO / "scripts").rglob("*") if f.is_file()}
        self.assertEqual(scripts - keyed, set())

    def test_todo_group_is_reported(self):
        with self.assertRaises(NotImplementedError):
            build.recipes.raw_steps("macos-arm64", "usd-nopy")


if __name__ == "__main__":
    unittest.main()
