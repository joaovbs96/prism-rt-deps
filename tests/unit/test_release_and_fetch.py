"""End to end on fake trees: build records -> release folder -> fetch_deps (offline) -> prefix."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from _fake import ROOT, make_component, licence_files, write
from deps_lib import group, pins as pinlib

import package as package_script

spec = importlib.util.spec_from_file_location("fetch_deps", ROOT / "consume" / "fetch_deps.py")
fetch_deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_deps)

PLATFORM = "linux-x86_64"


def build_fake_stack(tmp: Path, pins: dict) -> Path:
    root = tmp / "root"
    out = tmp / "built"
    components = {
        "base": make_component(root, "onetbb-2022.2.0", {"lib/libtbb.so": "tbb", "lib/cmake/TBB/TBBConfig.cmake": 'set(D "@ROOT@/include")'}),
        "usd-nopy": make_component(root, "openusd-26.08", {"lib/libusd.so": "usd"}),
        "usd-py312": make_component(root, "openusd-py", {"lib/libusdpy.so": "usd", "lib/python/pxr/__init__.py": "x"}),
        "mdl": make_component(root, "mdl-sdk-1", {"lib/libmdl.so": "mdl"}),
        "tools": make_component(root, "dxc-1", {"bin/dxc": "dxc"}),
        "openvdb": make_component(root, "openvdb-14.0.0", {"lib/libopenvdb.so": "vdb"}),
    }
    for g, comp in components.items():
        group.package_group(pins, PLATFORM, g, [comp], root, [tmp / "w"], out, 7)
    return out


class ReleaseAndFetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pins = pinlib.load_pins()
        # a repo root with its own pins.json, as a consumer's submodule has
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        shutil.copy(ROOT / "pins.json", self.repo / "pins.json")
        built = build_fake_stack(self.tmp, self.pins)
        self.release = self.tmp / "release"
        package_script.main(["release", "--in", str(built), "--out", str(self.release), "--commit", "a" * 40,
                             "--created", "2026-01-01T00:00:00Z"])

    def fetch(self, profile="wheel", **kw):
        if "lock" not in kw and "update_lock" not in kw:
            kw["no_lock"] = True
        return fetch_deps.fetch(profile=profile, repo_root=self.repo, cache_dir=self.tmp / "cache",
                                manifest_path=self.release / "manifest.json", assets_dir=self.release,
                                platform=PLATFORM, log=lambda *_: None, **kw)

    def test_release_folder_verifies(self):
        self.assertEqual(package_script.main(["verify", "--dir", str(self.release)]), 0)
        sbom = json.loads((self.release / "sbom.spdx.json").read_text())
        self.assertEqual(sbom["spdxVersion"], "SPDX-2.3")
        names = [p["name"] for p in sbom["packages"]]
        self.assertIn("openusd", names)
        self.assertIn("openvdb", names)
        self.assertNotIn("usd-fileformats", names)  # not one of the release's groups
        # a flipped byte is caught
        asset = next(self.release.glob("*-mdl.tar.xz"))
        asset.write_bytes(asset.read_bytes() + b"x")
        self.assertEqual(package_script.main(["verify", "--dir", str(self.release)]), 1)

    def test_profile_fetch_and_prefix_rewrite(self):
        prefix = self.fetch("wheel")
        self.assertTrue((prefix / ".complete").exists())
        self.assertTrue((prefix / "lib" / "libusd.so").exists())
        self.assertFalse((prefix / "lib" / "libusdpy.so").exists())  # the other USD variant is not in `wheel`
        cmake = (prefix / "lib/cmake/TBB/TBBConfig.cmake").read_text()
        self.assertIn(prefix.as_posix() + "/include", cmake)
        self.assertNotIn("@@PRISMRT_DEPS_PREFIX@@", cmake)
        self.assertIn("CMAKE_PREFIX_PATH", (prefix / "prism-deps.cmake").read_text())
        self.assertIn('PRISM_DXC', (prefix / "prism-deps.cmake").read_text())
        # a second call is a no-op
        self.assertEqual(self.fetch("wheel"), prefix)

    def test_check_prefix_script(self):
        import subprocess, sys
        prefix = self.fetch("wheel")
        script = ROOT / "tests" / "consumer" / "check_prefix.py"
        ok = subprocess.run([sys.executable, str(script), str(prefix)], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        write(prefix / "lib" / "cmake" / "own.cmake", f"set(P {prefix}/share)")
        own = subprocess.run([sys.executable, str(script), str(prefix)], capture_output=True, text=True)
        self.assertEqual(own.returncode, 0, own.stderr)
        write(prefix / "lib" / "cmake" / "bad.cmake", "set(P /__w/prism-rt-deps/prism-rt-deps/build)")
        bad = subprocess.run([sys.executable, str(script), str(prefix)], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("bad.cmake", bad.stderr)

    def test_full_profile_has_python_variant(self):
        prefix = self.fetch("full")
        self.assertTrue((prefix / "lib" / "libusdpy.so").exists())
        self.assertFalse((prefix / "lib" / "libusd.so").exists())
        self.assertIn(f'PRISM_DEPS_PYTHON_ROOT "{prefix.as_posix()}"', (prefix / "prism-deps.cmake").read_text())

    def test_windows_python_root_is_its_own_folder(self):
        text = fetch_deps.cmake_cache_file(Path("/p"), ["base", "usd-py312"], {"stack": "stack-2"}, "windows-x86_64")
        self.assertIn('Python3_ROOT_DIR "/p/python"', text)
        self.assertIn('/python" CACHE PATH', text)

    def test_lock_roundtrip_and_mismatch(self):
        lock = self.tmp / "deps.lock.json"
        self.fetch("usd-plugins", update_lock=lock, check_git=False)
        doc = json.loads(lock.read_text())
        self.assertEqual(doc["commit"], "a" * 40)
        self.fetch("usd-plugins", lock=lock, check_git=False)
        doc["manifest_sha256"] = "0" * 64
        lock.write_text(json.dumps(doc))
        shutil.rmtree(self.tmp / "cache" / f"stack-{self.pins['stack']}-linux-x86_64-usd-plugins")
        with self.assertRaises(fetch_deps.FetchError):
            self.fetch("usd-plugins", lock=lock, check_git=False)

    def test_tampered_asset_is_refused(self):
        asset = next(self.release.glob("*-base.tar.xz"))
        asset.write_bytes(asset.read_bytes() + b"x")
        with self.assertRaises(fetch_deps.FetchError):
            self.fetch("usd-plugins")

    def test_unknown_profile_and_platform(self):
        with self.assertRaises(fetch_deps.FetchError):
            self.fetch("nope")
        with self.assertRaises(fetch_deps.FetchError):
            fetch_deps.fetch(profile="full", repo_root=self.repo, cache_dir=self.tmp / "c2",
                             manifest_path=self.release / "manifest.json", assets_dir=self.release,
                             platform="macos-arm64", log=lambda *_: None)

    def test_overlapping_groups_are_refused_at_release(self):
        pins = self.pins
        root = self.tmp / "root2"
        out = self.tmp / "built2"
        a = make_component(root, "onetbb-1", {"lib/shared.so": "1"})
        b = make_component(root, "mdl-sdk-1", {"lib/shared.so": "2"})
        group.package_group(pins, PLATFORM, "base", [a], root, [], out, 0)
        group.package_group(pins, PLATFORM, "mdl", [b], root, [], out, 0)
        with self.assertRaises(SystemExit):
            package_script.main(["release", "--in", str(out), "--out", str(self.tmp / "r2"), "--commit", "b" * 40])


if __name__ == "__main__":
    unittest.main()
