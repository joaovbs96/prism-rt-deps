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

    def test_todo_group_is_reported(self):
        with self.assertRaises(NotImplementedError):
            build.recipes.raw_steps("macos-arm64", "usd-nopy")


if __name__ == "__main__":
    unittest.main()
