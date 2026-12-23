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
    return {(p, g, u["name"]): recipes.unit_key(pins, p, g, u["name"], repo)
            for p in recipes.RECIPES for g in pins["groups"] if "todo" not in recipes.RECIPES[p][g]
            for u in recipes.units(p, g)}


def linux(*names):
    return {("linux-x86_64", *n.split("/")) for n in names}


def everywhere(*names):
    return {(p, *n.split("/")) for p in ("linux-x86_64", "macos-arm64", "windows-x86_64") for n in names}


def fileformats():
    return {(p, "usd-fileformats", "plugins") for p in ("linux-x86_64", "macos-arm64")}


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

    def test_unit_keys_follow_pins_and_links(self):
        import copy
        from deps_lib import pins as pinlib
        pins = pinlib.load_pins()
        before = all_keys(pins, build.REPO)
        for section, edit, expected in (
            # the image libraries, and every unit that builds on them
            ("image_deps", lambda d: d["packages"][0].update(version="9.9.9"),
             everywhere("base/image", "usd-py312/usd", "usd-nopy/usd", "mdl/mdl", "openvdb/openvdb") | fileformats()
             | linux("usd-py312/python")),
            ("openusd", lambda d: d.update(version="9.9.9"), everywhere("usd-py312/usd", "usd-nopy/usd") | fileformats()),
            ("openvdb", lambda d: d.update(version="9.9.9"), everywhere("openvdb/openvdb")),
            ("dxc", lambda d: d.update(commit="0" * 40), linux("tools/dxc")),
        ):
            changed = copy.deepcopy(pins)
            edit(changed[section])
            after = all_keys(changed, build.REPO)
            self.assertEqual({k for k in before if before[k] != after[k]}, expected, section)
        # a pin below a section: the macOS clang build only follows its own pins
        changed = copy.deepcopy(pins)
        changed["mdl_sdk"]["boost"] = "other"
        after = all_keys(changed, build.REPO)
        self.assertEqual({k for k in before if before[k] != after[k]},
                         linux("mdl/mdl") | {("macos-arm64", "mdl", "mdl"), ("windows-x86_64", "mdl", "mdl")})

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

    def test_units_cover_their_groups(self):
        from deps_lib import pins as pinlib, recipes
        pins = pinlib.load_pins()
        for platform, groups in recipes.RECIPES.items():
            for group, recipe in groups.items():
                if "todo" in recipe:
                    continue
                where = f"{platform}/{group}"
                units = recipe["units"]
                self.assertEqual(sum(u["steps"] for u in units), len(recipe["steps"]), where)
                self.assertTrue(all(u["steps"] > 0 for u in units), where)
                self.assertLessEqual(len(units), recipes.MAX_UNITS, where)
                self.assertLessEqual(len(recipes.units(platform, "base")), recipes.MAX_BASE_UNITS, platform)
                outputs = [o for u in units for o in u["outputs"]]
                for component in recipe["components"]:
                    self.assertIn(component, outputs, where)
                earlier = set()
                for u in units:
                    for path in u["pins"]:
                        recipes._pin_value(pins, path)
                    for ref in u.get("links", []):
                        g, name = recipes._link(group, ref)
                        self.assertTrue(name in earlier if g == group else g in pins["groups"][group]["links"],
                                        f"{where}/{u['name']} links {ref}")
                        recipes._unit(platform, g, name)
                    earlier.add(u["name"])
                    paths = recipes.unit_paths(platform, group, u["name"])
                    self.assertTrue(all(p.startswith(("build/root/", "build/work/")) for p in paths), where)

    def test_cache_plan_lines(self):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build.main(["cache-plan", "--platform", "linux-x86_64", "--group", "usd-py312"])
        lines = out.getvalue().splitlines()
        self.assertIn("units=3", lines)
        self.assertIn("u1_name=python", lines)
        self.assertIn("base_units=2", lines)
        self.assertIn("build/root/openusd-*", lines)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build.main(["cache-plan", "--platform", "windows-x86_64", "--group", "tools"])
        self.assertEqual(out.getvalue().splitlines(), ["units=0", "base_units=0"])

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
            changed["platforms"]["windows-x86_64"]["unavailable_groups"] = []
            changed["python"]["_comment"] = "a comment"
            self.assertEqual(keys, all_keys(changed, repo))

    def test_a_script_changes_only_the_keys_of_the_units_that_run_it(self):
        import tempfile
        from pathlib import Path
        from deps_lib import pins as pinlib
        pins = pinlib.load_pins()
        cases = {
            "scripts/linux/build_dxc_linux.sh": linux("tools/dxc"),
            # and the units that build on the image libraries
            "scripts/linux/build_image_deps_linux.sh": linux("base/image", "usd-py312/python", "usd-py312/usd", "usd-nopy/usd",
                                                             "mdl/mdl", "openvdb/openvdb", "usd-fileformats/plugins"),
            "scripts/linux/build_python_linux.sh": linux("usd-py312/python", "usd-py312/usd", "usd-fileformats/plugins"),
            "scripts/linux/build_osd_materialx_linux.sh": linux("usd-py312/osd-materialx", "usd-py312/usd", "usd-nopy/osd-materialx",
                                                                "usd-nopy/usd", "usd-fileformats/plugins"),
            "scripts/macos/build_clang_macos.sh": {("macos-arm64", "mdl", "clang"), ("macos-arm64", "mdl", "mdl")},
            "scripts/macos/build_onetbb_macos.sh": {("macos-arm64", g, u) for g, u in
                                                    (("base", "cpu"), ("base", "oidn"), ("usd-py312", "usd"), ("usd-nopy", "usd"),
                                                     ("openvdb", "openvdb"), ("usd-fileformats", "plugins"))},
            "scripts/unix/build_mdl_sdk.sh": linux("mdl/mdl") | {("macos-arm64", "mdl", "mdl")},
            "scripts/openvdb_check/main.cpp": everywhere("openvdb/openvdb"),
            "scripts/windows/fetch_python_windows.ps1": {("windows-x86_64", "usd-py312", "python"), ("windows-x86_64", "usd-py312", "usd")},
            "scripts/windows/deps.psm1": {k for k in all_keys(pins, build.REPO) if k[0] == "windows-x86_64"},
            "ci/msvc_env.ps1": {k for k in all_keys(pins, build.REPO) if k[0] == "windows-x86_64"},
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
                    for u in recipes.units(p, g):
                        keyed |= set(recipes.script_files(p, g, build.REPO, u["name"]))
        scripts = {f.relative_to(build.REPO).as_posix() for f in (build.REPO / "scripts").rglob("*") if f.is_file()}
        self.assertEqual(scripts - keyed, set())

    def test_a_unit_runs_only_its_steps(self):
        import sys, tempfile
        from pathlib import Path
        def make(name):
            return [sys.executable, "-c", f"import os, sys; os.makedirs(os.path.join(sys.argv[1], {name!r}))", "{root}"]
        saved = build.recipes.RECIPES["macos-arm64"]["tools"]
        build.recipes.RECIPES["macos-arm64"]["tools"] = {
            "steps": [make("a-1"), make("b-1"), make("c-1")], "components": ["a-*", "b-*", "c-*"],
            "units": [{"name": "a", "steps": 1, "outputs": ["a-*"], "pins": []},
                      {"name": "bc", "steps": 2, "outputs": ["b-*", "c-*", "{work}/d-*"], "pins": []}]}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                common = ["build", "--platform", "macos-arm64", "--group", "tools", "--work", str(tmp / "w"),
                          "--root", str(tmp / "r"), "--no-retry"]
                with self.assertRaises(FileNotFoundError):  # {work}/d-* was not made
                    build.main([*common, "--unit", "bc"])
                self.assertEqual(sorted(x.name for x in (tmp / "r").iterdir()), ["b-1", "c-1"])
                (tmp / "w" / "d-1").mkdir()
                self.assertEqual(build.main([*common, "--unit", "a"]), 0)
                self.assertEqual(sorted(x.name for x in (tmp / "r").iterdir()), ["a-1", "b-1", "c-1"])
        finally:
            build.recipes.RECIPES["macos-arm64"]["tools"] = saved

    def test_todo_group_is_reported(self):
        with self.assertRaises(NotImplementedError):
            build.recipes.raw_steps("windows-x86_64", "usd-fileformats")

    def test_cache_plan_refuses_a_group_on_another_than_base(self):
        with self.assertRaises(ValueError):
            build.recipes.cache_plan(build.pinlib.load_pins(), "linux-x86_64", "usd-fileformats", build.REPO)


if __name__ == "__main__":
    unittest.main()
