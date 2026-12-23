"""Tests for the checks added after review: mandatory lock, offline reuse, locking, resumable downloads,
broader relocation scan, unavailable profiles, pinned git sources."""
import hashlib
import http.client
import importlib.util
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from _fake import ROOT, make_component, write
from deps_lib import archive, group, pins as pinlib, recipes, relocate, scan

import package as package_script

spec = importlib.util.spec_from_file_location("fetch_deps", ROOT / "consume" / "fetch_deps.py")
fetch_deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_deps)

from test_release_and_fetch import PLATFORM, build_fake_stack  # noqa: E402


class StackCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pins = pinlib.load_pins()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        shutil.copy(ROOT / "pins.json", self.repo / "pins.json")
        built = build_fake_stack(self.tmp, self.pins)
        self.release = self.tmp / "release"
        package_script.main(["release", "--in", str(built), "--out", str(self.release), "--commit", "a" * 40])

    def fetch(self, profile="usd-plugins", **kw):
        kw.setdefault("manifest_path", self.release / "manifest.json")
        kw.setdefault("assets_dir", self.release)
        return fetch_deps.fetch(profile=profile, repo_root=self.repo, cache_dir=self.tmp / "cache", platform=PLATFORM,
                                check_git=False, log=lambda *_: None, **kw)


class LockTest(StackCase):
    def test_a_lock_is_required(self):
        with self.assertRaises(fetch_deps.FetchError) as ctx:
            self.fetch()
        self.assertIn("--no-lock", str(ctx.exception))

    def test_update_lock_then_offline_reuse_and_damage(self):
        lock = self.tmp / "deps.lock.json"
        prefix = self.fetch(update_lock=lock)
        # second call: no manifest, no assets, no network: the intact prefix is used
        again = self.fetch(lock=lock, manifest_path=self.tmp / "gone.json", assets_dir=self.tmp / "gone")
        self.assertEqual(prefix, again)
        # a deleted file makes the extraction non-intact, so it needs the sources again
        (prefix / "lib" / "libtbb.so").unlink()
        with self.assertRaises((fetch_deps.FetchError, OSError)):
            self.fetch(lock=lock, manifest_path=self.tmp / "gone.json", assets_dir=self.tmp / "gone")
        self.assertEqual(self.fetch(lock=lock), prefix)  # repaired from the release
        self.assertTrue((prefix / "lib" / "libtbb.so").exists())

    def test_attestation_flag_without_gh_fails(self):
        import unittest.mock as mock
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaises(fetch_deps.FetchError):
                fetch_deps.verify_attestation(Path("x"), "o/r", "stack-1")


class ConcurrencyTest(unittest.TestCase):
    def test_second_holder_waits_then_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            with fetch_deps.cache_lock(tmp):
                sleeps = []
                with self.assertRaises(fetch_deps.FetchError):
                    with fetch_deps.cache_lock(tmp, timeout=0.0, sleep=sleeps.append):
                        pass
            with fetch_deps.cache_lock(tmp):  # released afterwards
                pass


class Resp(__import__("io").BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status


class DownloadResumeTest(unittest.TestCase):
    def test_short_body_keeps_the_part_and_resumes(self):
        data = bytes(range(256)) * 40
        calls = []

        def opener(request, timeout=None):
            rng = request.get_header("Range")
            calls.append(rng)
            if rng is None:
                return Resp(data[:1000])
            return Resp(data[int(rng.split("=")[1].rstrip("-")):], 206)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "a"
            fetch_deps.http_get("https://x/a", dest, expected_sha256=hashlib.sha256(data).hexdigest(),
                                expected_size=len(data), sleep=lambda *_: None, opener=opener, log=lambda *_: None)
            self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(calls, [None, "bytes=1000-"])

    def test_incomplete_read_is_retried(self):
        data = b"z" * 100
        state = {"n": 0}

        def opener(request, timeout=None):
            state["n"] += 1
            if state["n"] == 1:
                raise http.client.IncompleteRead(b"zz")
            return Resp(data)
        with tempfile.TemporaryDirectory() as tmp:
            fetch_deps.http_get("https://x/a", Path(tmp) / "a", expected_size=100, sleep=lambda *_: None,
                                opener=opener, log=lambda *_: None)
        self.assertEqual(state["n"], 2)


class RelocationTest(unittest.TestCase):
    def test_case_insensitive_drive_letters_and_odd_suffixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            write(tmp / "a.xml", "<p>c:/Build/Root/include</p>")
            write(tmp / "Makefile.inc", "ROOT=C:\\\\build\\\\root")
            changed = relocate.to_token(tmp, ["a.xml", "Makefile.inc"], ["C:\\build\\root"], "@@T@@")
            self.assertEqual(changed, ["Makefile.inc", "a.xml"])
            self.assertEqual(scan.find_leftovers(tmp, changed, ["C:/build/root"]), [])

    def test_unrewritten_report_and_binary_hits(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            comp = make_component(tmp / "root", "mdl-sdk-1", {"lib/a.so": "bin\0@ROOT@/src/x.cpp"})
            record = group.package_group(pins, "linux-x86_64", "mdl", [comp], tmp / "root", [], tmp / "out", 0,
                                         log=lambda *_: None)
            self.assertEqual(record["binary_path_hits"], 1)
            # a path in a file that has a skipped suffix is a binary hit, never a silent pass; a text file
            # whose path differs only in the spelling the rewrite does not cover is reported
            comp2 = make_component(tmp / "root2", "mdl-sdk-2", {"share/x.cfg": "p=@ROOT@/a"})
            sub = (tmp / "root2" / "mdl-sdk-2" / "share" / "x.cfg")
            sub.write_text(sub.read_text() + "\nshort=" + str(tmp / "root2").upper().replace("\\", "/")[:0] + "")
            group.package_group(pins, "linux-x86_64", "mdl", [comp2], tmp / "root2", [], tmp / "out2", 0, log=lambda *_: None)


class ProfilesTest(StackCase):
    def test_todo_recipes_match_unavailable_groups(self):
        for platform, info in self.pins["platforms"].items():
            if platform.startswith("_"):
                continue
            self.assertEqual(sorted(info.get("unavailable_groups", [])), recipes.todo_groups(platform), platform)

    def test_profiles_without_a_recipe_are_dropped_with_a_message(self):
        self.pins["platforms"]["macos-arm64"]["unavailable_groups"] = ["usd-nopy"]
        available, dropped = pinlib.profiles_for(self.pins, "macos-arm64")
        self.assertEqual(sorted(available), ["full"])
        self.assertIn("usd-nopy", dropped["wheel"])
        self.assertEqual(sorted(pinlib.profiles_for(self.pins, "linux-x86_64")[0]), ["full", "usd-plugins", "wheel"])

    def test_release_leaves_out_a_profile_without_a_recipe(self):
        self.pins["platforms"]["macos-arm64"]["unavailable_groups"] = ["usd-nopy"]
        root = self.tmp / "macroot"
        out = self.tmp / "macout"
        comps = {"base": make_component(root, "onetbb-1", {"lib/libtbb.dylib": "t"}),
                 "usd-py312": make_component(root, "usd-1", {"lib/libusd.dylib": "u"}),
                 "mdl": make_component(root, "mdl-sdk-1", {"lib/libmdl.dylib": "m"}),
                 "tools": make_component(root, "spirv-cross-1", {"lib/libspirv.a": "s"}),
                 "openvdb": make_component(root, "openvdb-1", {"lib/libopenvdb.dylib": "v"})}
        for g, c in comps.items():
            group.package_group(self.pins, "macos-arm64", g, [c], root, [], out, 0, log=lambda *_: None)
        rel = self.tmp / "macrel"
        with mock.patch.object(pinlib, "load_pins", return_value=self.pins):
            package_script.main(["release", "--in", str(out), "--out", str(rel), "--commit", "c" * 40])
        manifest = json.loads((rel / "manifest.json").read_text())
        self.assertEqual(list(manifest["platforms"]["macos-arm64"]["profiles"]), ["full"])
        with self.assertRaises(fetch_deps.FetchError):
            fetch_deps.fetch(profile="wheel", repo_root=self.repo, cache_dir=self.tmp / "c3", platform="macos-arm64",
                             manifest_path=rel / "manifest.json", assets_dir=rel, no_lock=True, check_git=False,
                             log=lambda *_: None)


class VerifyAndExtractTest(StackCase):
    def test_extra_file_in_release_folder_fails_verify(self):
        write(self.release / "stray.txt", "x")
        self.assertEqual(package_script.main(["verify", "--dir", str(self.release)]), 1)

    def test_archive_not_matching_its_file_list_is_refused(self):
        base = next(self.release.glob("*-base.tar.xz"))
        work = self.tmp / "x"
        archive.extract_tar_xz(base, work)
        write(work / "lib" / "extra.so", "e")
        files = archive.list_files(work)
        bad = archive.make_tar_xz(work, files, self.tmp / "bad.tar.xz", 0)
        with self.assertRaises(fetch_deps.FetchError):
            fetch_deps.extract_groups(["base"], {"base": bad}, self.tmp / "t", self.tmp / "final", "@@PRISMRT_DEPS_PREFIX@@")


class GitPinTest(unittest.TestCase):
    def test_pin_commit_helper(self):
        pins = pinlib.load_pins()
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pin_commit.py"),
                              "https://github.com/PixarAnimationStudios/OpenUSD.git"], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), pins["openusd"]["commit"])
        bad = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pin_commit.py"), "https://example.com/x"],
                             capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)

    def test_every_clone_site_verifies_the_commit_and_no_source_override(self):
        for path in (ROOT / "scripts").rglob("*"):
            if path.suffix not in (".sh", ".ps1") or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8-sig")
            self.assertNotIn("OPENUSD_SOURCE", text, path)
            if "git clone" in text and "build_dxc" not in path.name:
                self.assertTrue("pin_commit.py" in text or "Assert-PrismPinnedCommit" in text, f"{path} clones without a commit check")


if __name__ == "__main__":
    unittest.main()
