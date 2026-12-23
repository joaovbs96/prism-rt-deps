import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _fake import ROOT, make_component, licence_files, write  # noqa: F401
from deps_lib import archive, elf, group, manifest, pins as pinlib, relocate, scan, stage, recipes, steps


class ArchiveTest(unittest.TestCase):
    def test_glob_matching(self):
        self.assertTrue(archive.matches("lib/python3.12/site-packages/PySide6/x.so", ["**/site-packages/PySide6*/**"]))
        self.assertTrue(archive.matches("a.pdb", ["**/*.pdb"]))
        self.assertTrue(archive.matches("bin/a.pdb", ["**/*.pdb"]))
        self.assertFalse(archive.matches("bin/a.pdbx", ["**/*.pdb"]))
        self.assertFalse(archive.matches("include/boost/a.hpp", ["boost/**"]))

    def test_tar_is_deterministic_and_extracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            write(tmp / "p" / "bin" / "tool", "#!/bin/sh\n", 0o755)
            write(tmp / "p" / "lib" / "a.so", "elf")
            files = archive.list_files(tmp / "p")
            a = archive.make_tar_xz(tmp / "p", files, tmp / "a.tar.xz", 1000)
            (tmp / "p" / "lib" / "a.so").touch()  # new mtime must not matter
            b = archive.make_tar_xz(tmp / "p", files, tmp / "b.tar.xz", 1000)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            names = archive.extract_tar_xz(a, tmp / "out")
            self.assertEqual(sorted(names), files)
            with self.assertRaises(FileExistsError):
                archive.extract_tar_xz(a, tmp / "out2", forbid_overwrite_in={"lib/a.so"})

    def test_case_collision_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            problems = archive.check_layout(tmp, ["a/File.h", "a/file.h"], windows=True)
            self.assertTrue(any("case" in p for p in problems))


class StageRelocateTest(unittest.TestCase):
    def test_merge_refuses_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            a = make_component(tmp, "a", {"lib/x.so": "1"})
            b = make_component(tmp, "b", {"lib/x.so": "2"})
            with self.assertRaises(FileExistsError):
                stage.merge_components([a, b], tmp / "stage")

    def test_token_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            comp = make_component(tmp, "usd", {"lib/cmake/pxrConfig.cmake": 'set(D "@ROOT@/include")\nset(E "@ROOT@\\\\x")',
                                               "bin/tool.dll": "bin\0@ROOT@"})
            staging = tmp / "stage"
            files = stage.merge_components([comp], staging)
            fixed = relocate.to_token(staging, files, [str(comp)], "@@T@@")
            self.assertEqual(fixed, ["lib/cmake/pxrConfig.cmake"])  # the binary is left alone
            self.assertNotIn(comp.as_posix(), (staging / fixed[0]).read_text())
            self.assertEqual(relocate.from_token(staging, fixed, "@@T@@", tmp / "final"), 1)
            self.assertIn((tmp / "final").as_posix() + "/include", (staging / fixed[0]).read_text())

    def test_leftovers_and_forbidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            write(tmp / "a.cmake", "/build/box/x")
            self.assertEqual(len(scan.find_leftovers(tmp, ["a.cmake"], ["/build/box"])), 1)
            self.assertEqual(scan.forbidden_files(["lib/libmetalirconverter.dylib", "lib/ok.so"], ["**/libmetalirconverter*"]),
                             ["lib/libmetalirconverter.dylib"])
            self.assertEqual(scan.missing_licences(["share/licenses/zlib/LICENSE"], ["zlib", "fmt"]), ["fmt"])

    def test_every_library_inside_python_needs_its_licence(self):
        def problems(files: dict[str, str]) -> list[str]:
            with tempfile.TemporaryDirectory() as tmp:
                for rel, text in files.items():
                    write(Path(tmp) / rel, text)
                return scan.python_licence_problems(tmp, list(files))
        ctypes = {"lib/python3.12/lib-dynload/_ctypes.cpython-312-darwin.so": "ffi_prep_cif"}
        cpython = "share/licenses/cpython/LICENSE.libffi.txt"
        self.assertEqual(problems({**ctypes, cpython: "libffi - Copyright (c) 1996-2019"}), [])
        self.assertEqual(problems({**ctypes, "share/licenses/libffi/LICENSE": "x"}), [])
        self.assertEqual(len(problems({**ctypes, cpython: "another text"})), 1)
        self.assertEqual(len(problems({"python/DLLs/libffi-8.dll": "ffi_prep_cif"})), 1)
        self.assertEqual(len(problems({"python/DLLs/new.dll": "a library without an entry"})), 1)
        self.assertEqual(problems({"lib/libother.so": "ffi_prep_cif"}), [])


class GroupTest(unittest.TestCase):
    def test_package_group_excludes_and_rewrites(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            root = tmp / "root"
            comp = make_component(root, "openusd-26.08", {
                "lib/cmake/pxr/pxrConfig.cmake": 'set(P "@ROOT@")',
                "lib/python3.12/site-packages/PySide6/QtCore.so": "qt",
                "lib/libusd.so": "elf",
                **licence_files("openusd", "opensubdiv", "materialx", "cpython")})
            record = group.package_group(pins, "linux-x86_64", "usd-py312", [comp], root, [tmp / "work"], tmp / "out", 5)
            self.assertEqual(record["text_fixups"], 1)
            names = archive.extract_tar_xz(tmp / "out" / "linux-x86_64" / record["file"], tmp / "x")
            self.assertNotIn("lib/python3.12/site-packages/PySide6/QtCore.so", names)
            self.assertIn("share/prism-rt-deps/usd-py312.json", names)

    def test_windows_bin_has_the_stacks_onetbb(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            root = tmp / "root"
            tbb = make_component(root, "tbb", {f"redist/intel64/vc14/{n}.dll": "new" for n in ("tbb12", "tbbmalloc")})
            embree = make_component(root, "embree", {f"bin/{n}.dll": "old" for n in ("embree4", "tbb12", "tbbmalloc")})
            record = group.package_group(pins, "windows-x86_64", "base", [tbb, embree], root, [], tmp / "out", 0, log=lambda *_: None)
            archive.extract_tar_xz(tmp / "out" / "windows-x86_64" / record["file"], tmp / "x")
            self.assertEqual({n: (tmp / "x" / "bin" / f"{n}.dll").read_text() for n in ("embree4", "tbb12", "tbbmalloc")},
                             {"embree4": "old", "tbb12": "new", "tbbmalloc": "new"})

    def test_remove_tree_removes_read_only_files(self):
        import os, stat
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree"
            (tree / "sub").mkdir(parents=True)
            locked = tree / "sub" / "locked.h"
            locked.write_text("x")
            os.chmod(locked, stat.S_IREAD)
            group.remove_tree(tree)
            self.assertFalse(tree.exists())

    def test_forbidden_file_stops_packaging(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            comp = make_component(tmp / "root", "mdl-sdk-x", {"lib/nvcuda.dll": "x"})
            with self.assertRaises(group.PackagingError):
                group.package_group(pins, "linux-x86_64", "mdl", [comp], tmp / "root", [], tmp / "out", 0)

    def test_symbols_split_on_windows(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            comp = make_component(tmp / "root", "mdl", {"bin/mdl.dll": "dll", "bin/mdl.pdb": "pdb"})
            record = group.package_group(pins, "windows-x86_64", "mdl", [comp], tmp / "root", [], tmp / "out", 0)
            self.assertIn("symbols", record)
            main = archive.extract_tar_xz(tmp / "out" / "windows-x86_64" / record["file"], tmp / "m")
            self.assertNotIn("bin/mdl.pdb", main)


class ManifestTest(unittest.TestCase):
    def test_disjoint_check(self):
        lists = {"base": ["a", "share/prism-rt-deps/base.json"], "mdl": ["a", "share/prism-rt-deps/mdl.json"]}
        errors = manifest.check_disjoint(lists, {"full": ["base", "mdl"]})
        self.assertEqual(len(errors), 1)

    def test_recipes_cover_every_group_and_platform(self):
        pins = pinlib.load_pins()
        for platform, groups in recipes.RECIPES.items():
            self.assertEqual(set(groups), set(pins["groups"]), platform)
            for g in pins["groups"]:
                recipes.group_packages(pins, platform, g)

    def test_every_platform_ships_cpython(self):
        pins = pinlib.load_pins()
        for platform in recipes.RECIPES:
            names = [p["name"] for p in recipes.group_packages(pins, platform, "usd-py312")]
            self.assertIn("cpython", names, platform)

    def test_placeholder_expansion(self):
        pins = pinlib.load_pins()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "python-3.12.16" / "bin").mkdir(parents=True)
            ctx = steps.make_context(pins, "linux-x86_64", tmp / "w", tmp, 4, ROOT)
            out = steps.expand("{glob:python-*}", ctx)
            self.assertTrue(out[0].endswith("python-3.12.16"))
            self.assertEqual(steps.expand("oidn-{pin:oidn.version}", ctx), [f"oidn-{pins['oidn']['version']}"])
            reqs = steps.expand("{pip_requirements}", ctx)
            self.assertIn("PySide6==6.7.2", reqs)
            with self.assertRaises(FileNotFoundError):
                steps.expand("{glob:nothing-*}", ctx)


class RunPathTest(unittest.TestCase):
    ROOTS = ["/b/root/onetbb-2022.2.0", "/b/root/oidn-2.5.1", "/b/root"]

    def test_component_entries_become_origin_relative(self):
        self.assertEqual(elf.rewrite_entries("lib/libOpenImageDenoise_device_cpu.so.2",
                                             ["/b/root/oidn-2.5.1/lib", "/b/root/onetbb-2022.2.0/lib"], self.ROOTS),
                         ["$ORIGIN"])
        self.assertEqual(elf.rewrite_entries("bin/tool", ["/b/root/onetbb-2022.2.0/lib"], self.ROOTS),
                         ["$ORIGIN/../lib"])
        self.assertEqual(elf.rewrite_entries("lib/python/pxr/Usd/_usd.so", ["/b/root/oidn-2.5.1/lib"], self.ROOTS),
                         ["$ORIGIN/../../.."])

    def test_origin_and_foreign_entries_stay(self):
        self.assertEqual(elf.rewrite_entries("lib/a.so", ["$ORIGIN", "/b/root/oidn-2.5.1/lib", "/opt/other/lib"],
                                             self.ROOTS),
                         ["$ORIGIN", "/opt/other/lib"])
        self.assertEqual(elf.rewrite_entries("lib/a.so", ["$ORIGIN/../lib64"], self.ROOTS), ["$ORIGIN/../lib64"])

    def test_readelf_is_needed_only_for_elf_files(self):
        # Without readelf (macOS hosts), a tree without ELF files has nothing to check; one with an
        # ELF file is still reported, never passed unchecked.
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(elf.shutil, "which", return_value=None):
            write(Path(tmp) / "lib/notes.txt", "text")
            self.assertEqual(elf.relative_runpaths(tmp, ["lib/notes.txt"], []), ([], []))
            (Path(tmp) / "lib/liba.so").write_bytes(b"\x7fELF" + bytes(60))
            changed, problems = elf.relative_runpaths(tmp, ["lib/notes.txt", "lib/liba.so"], [])
            self.assertEqual(changed, [])
            self.assertEqual(len(problems), 1)
            self.assertIn("readelf not found", problems[0])

    def test_prefix_of_a_name_is_not_a_component(self):
        # /b/root/oidn-2.5.10 is not under /b/root/oidn-2.5.1; the build root itself still maps it
        self.assertEqual(elf.rewrite_entries("lib/a.so", ["/b/root/oidn-2.5.10/lib"], self.ROOTS),
                         ["$ORIGIN/../oidn-2.5.10/lib"])


class StackComponentsTest(unittest.TestCase):
    """Paths into any group's component map to the prefix, for each platform's layout."""

    LAYOUTS = {
        "linux-x86_64": (["image-deps-oiio3.1.14.0-ocio2.6.0", "onetbb-2022.2.0", "openusd-26.08", "python-3.12.16"],
                         "openusd-26.08"),
        "windows-x86_64": (["image-deps-oiio3.1.14.0-ocio2.6.0", "prebuilt/tbb/oneapi-tbb-2022.2.0", "prebuilt/embree",
                            "usd-stack/usd", "usd-stack/mtlx"], "usd-stack/usd"),
        "macos-arm64": (["image-deps-oiio3.1.14.0-ocio2.6.0", "onetbb-2022.2.0", "usd-stack/usd", "usd-stack/osd"],
                        "usd-stack/usd"),
    }

    def test_every_group_component_maps_to_the_prefix(self):
        for platform, (dirs, own) in self.LAYOUTS.items():
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "root"
                for d in dirs:
                    (root / d / "include").mkdir(parents=True)
                (root / "venv").mkdir()  # not a component
                found = recipes.stack_components(platform, root)
                self.assertEqual(sorted(found), sorted(root / d for d in dirs))
                usd = root / own
                (usd / "cmake").mkdir()
                text = usd / "cmake" / "pxrTargets.cmake"
                others = [root / d for d in dirs if d != own]
                text.write_text(";".join(f"{d}/include" for d in others) + f";{root}/venv/x\n", encoding="utf-8")
                prefixes = [usd, *[c for c in found if c != usd]]
                relocate.to_token(usd, ["cmake/pxrTargets.cmake"], [str(c) for c in prefixes] + [str(root)], "@PREFIX@")
                self.assertEqual(text.read_text(encoding="utf-8"),
                                 ";".join("@PREFIX@/include" for _ in others) + ";@PREFIX@/venv/x\n")

    def test_groups_not_built_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "onetbb-2022.2.0").mkdir()
            self.assertEqual(recipes.stack_components("linux-x86_64", Path(tmp)), [Path(tmp) / "onetbb-2022.2.0"])


if __name__ == "__main__":
    unittest.main()


class NeededLibrariesTest(unittest.TestCase):
    def test_profile_libraries_and_system_ones_are_found(self):
        groups = {"base": ({"libtbb.so.12", "libOpenImageIO.so.3.1"}, {"lib/libOpenImageIO.so.3.1": ["libtbb.so.12", "libc.so.6"]}),
                  "usd-nopy": ({"libusd_hd.so"}, {"lib/libusd_hd.so": ["libtbb.so.12", "libGL.so.1", "libstdc++.so.6"]})}
        self.assertEqual(elf.missing_libraries(groups), [])

    def test_library_outside_the_prefix_is_reported(self):
        groups = {"usd-py312": ({"_ctypes.so"}, {"lib/python3.12/lib-dynload/_ctypes.so": ["libffi.so.6", "libc.so.6"]})}
        problems = elf.missing_libraries(groups)
        self.assertEqual(len(problems), 1)
        self.assertIn("libffi.so.6", problems[0])
        # a group of another profile does not provide it
        self.assertIn("libgomp.so.1", elf.missing_libraries({"usd-nopy": (set(), {"lib/a.so": ["libgomp.so.1"]})})[0])

    def test_not_elf(self):
        self.assertIsNone(elf.needed_from_bytes(b"#!/bin/sh\n"))
        self.assertIsNone(elf.needed_from_bytes(b"\x7fELF\x01\x01" + b"\0" * 60))  # 32-bit

    @unittest.skipUnless(sys.platform.startswith("linux") and Path(sys.executable).is_file(), "needs a Linux ELF file")
    def test_reads_the_interpreter(self):
        needed = elf.needed_from_bytes(Path(os.path.realpath(sys.executable)).read_bytes())
        self.assertIsInstance(needed, list)
        self.assertTrue(any(n.startswith("libc.so") for n in needed) or needed == [])
