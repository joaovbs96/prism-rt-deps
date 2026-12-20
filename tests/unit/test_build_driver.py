import os
import unittest
from types import SimpleNamespace

from _fake import ROOT  # noqa: F401
import build


class RetryTest(unittest.TestCase):
    def test_one_retry_is_logged(self):
        calls, logged = [], []
        results = iter([1, 0])

        def runner(argv, env):
            calls.append(argv)
            return SimpleNamespace(returncode=next(results))
        original = build.log_retry
        build.log_retry = logged.append
        try:
            retries = build.run_step({"argv": ["x", "y"], "env": {}}, True, runner=runner, sleep=lambda *_: None)
        finally:
            build.log_retry = original
        self.assertEqual((retries, len(calls), len(logged)), (1, 2, 1))

    def test_second_failure_fails_the_step(self):
        original = build.log_retry
        build.log_retry = lambda m: None
        try:
            with self.assertRaises(SystemExit):
                build.run_step({"argv": ["x"], "env": {}}, True, runner=lambda a, env: SimpleNamespace(returncode=3),
                               sleep=lambda *_: None)
            calls = []
            with self.assertRaises(SystemExit):
                build.run_step({"argv": ["x"], "env": {}}, False, runner=lambda a, env: calls.append(1) or SimpleNamespace(returncode=3))
            self.assertEqual(len(calls), 1)
        finally:
            build.log_retry = original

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
            repo = Path(tmp)
            for part in ("scripts", "deps_lib"):
                shutil.copytree(build.REPO / part, repo / part)
            shutil.copy(build.REPO / "build.py", repo)
            keys = {(p, g): recipes.cache_key(pins, p, g, repo) for p in recipes.RECIPES for g in pins["groups"]
                    if "todo" not in recipes.RECIPES[p][g]}
            for name in ("archive", "manifest", "sbom", "scan", "stage", "relocate", "elf", "group"):
                with open(repo / "deps_lib" / f"{name}.py", "a") as f:
                    f.write("\n# packaging change\n")
            (repo / "package.py").write_text("# packaging change\n")
            changed = copy.deepcopy(pins)
            changed["stack"] += 1
            changed["limits"]["max_asset_bytes"] += 1
            changed["forbidden"]["paths"].append("**/*.foo")
            changed["groups"]["usd-py312"]["exclude"].append("**/foo/**")
            for (p, g), key in keys.items():
                self.assertEqual(key, recipes.cache_key(changed, p, g, repo), (p, g))

    def test_todo_group_is_reported(self):
        with self.assertRaises(NotImplementedError):
            build.recipes.raw_steps("macos-arm64", "usd-nopy")


if __name__ == "__main__":
    unittest.main()
