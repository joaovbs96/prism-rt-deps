import copy
import unittest

from _fake import ROOT  # noqa: F401
from deps_lib import pins as pinlib


class PinsTest(unittest.TestCase):
    def setUp(self):
        self.pins = pinlib.load_pins()

    def test_repository_pins_are_consistent(self):
        self.assertEqual(pinlib.validate_pins(self.pins), [])

    def test_bad_hash_is_reported(self):
        bad = copy.deepcopy(self.pins)
        bad["image_deps"]["packages"][0]["sha512"] = "abc"
        self.assertTrue(any("zlib" in e and "sha512" in e for e in pinlib.validate_pins(bad)))

    def test_licence_texts_are_of_the_python_that_ships(self):
        bad = copy.deepcopy(self.pins)
        bad["python"]["windows_package"].update(release="20990101", cpython="3.12.99")
        errors = [e for e in pinlib.validate_pins(bad) if e.startswith("python_licences")]
        self.assertEqual(len(errors), len(self.pins["python_licences"]["files"]))

    def test_profile_must_contain_linked_groups_and_no_conflicts(self):
        bad = copy.deepcopy(self.pins)
        bad["profiles"]["wheel"] = ["usd-nopy"]
        errors = pinlib.validate_pins(bad)
        self.assertTrue(any("links base" in e for e in errors))
        bad["profiles"]["wheel"] = ["base", "usd-nopy", "usd-py312"]
        self.assertTrue(any("conflicts" in e for e in pinlib.validate_pins(bad)))

    def test_sources_have_urls_and_hashes(self):
        sources = pinlib.iter_sources(self.pins)
        names = {s["name"] for s in sources}
        for expected in ("zlib", "openusd", "onetbb", "oidn", "boost", "mdl-sdk", "dxc", "clang-linux"):
            self.assertIn(expected, names)
        for s in sources:
            self.assertTrue(s["url"].startswith("https://"), s)
            if s["kind"] != "git":
                self.assertIn(s["alg"], ("sha256", "sha512"))
        tiff = next(s for s in sources if s["name"] == "tiff")
        self.assertEqual(tiff["url"], "https://gitlab.com/libtiff/libtiff/-/archive/v4.7.2/libtiff-v4.7.2.tar.gz")

    def test_source_names_are_unique(self):
        # The package table and the SBOM are keyed by name: the file format plugins' fmt must not
        # replace the image libraries' fmt.
        names = [s["name"] for s in pinlib.iter_sources(self.pins)]
        self.assertEqual(sorted(n for n in set(names) if names.count(n) > 1), [])
        self.assertIn("usd-fileformats-fmt", names)
        googletest = next(s for s in pinlib.iter_sources(self.pins) if s["name"] == "usd-fileformats-googletest")
        self.assertEqual(googletest["kind"], "build-input")

    def test_openvdb_source_is_the_tag_archive(self):
        openvdb = next(s for s in pinlib.iter_sources(self.pins) if s["name"] == "openvdb")
        self.assertEqual(openvdb["url"], "https://github.com/AcademySoftwareFoundation/openvdb/archive/v14.0.0.tar.gz")
        self.assertEqual(openvdb["kind"], "source")

    def test_release_title_names_headline_versions(self):
        self.assertEqual(pinlib.release_title(self.pins),
                         "stack-2: OpenUSD 26.11.1, MaterialX 1.39.6, MDL SDK 2026.0.2, OpenVDB 14.0.0, OpenImageIO 3.1.14.0, OpenColorIO 2.6.0")


class SchemaFilesTest(unittest.TestCase):
    def test_schemas_are_valid_json_and_name_what_the_code_requires(self):
        import json
        manifest = json.loads((ROOT / "schema" / "manifest.schema.json").read_text())
        group = json.loads((ROOT / "schema" / "group.schema.json").read_text())
        asset = manifest["properties"]["platforms"]["additionalProperties"]["properties"]["assets"]["additionalProperties"]
        self.assertEqual(set(asset["required"]), {"file", "sha256", "size", "file_count", "file_list_sha256", "links", "conflicts", "packages"})
        self.assertIn("text_fixups", group["required"])


if __name__ == "__main__":
    unittest.main()
