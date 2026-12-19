import hashlib
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path

from _fake import ROOT  # noqa: F401
from deps_lib import download
import importlib.util

spec = importlib.util.spec_from_file_location("fetch_deps", ROOT / "consume" / "fetch_deps.py")
fetch_deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_deps)


class Response(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status


class Flaky:
    """Fails `failures` times with URLError, then serves data; honours Range after a partial body."""
    def __init__(self, data, failures):
        self.data, self.failures, self.calls = data, failures, 0

    def library(self, url, offset, timeout):
        return self._serve(offset)

    def consumer(self, request, timeout=None):
        offset = 0
        range_header = request.get_header("Range")
        if range_header:
            offset = int(range_header.split("=")[1].rstrip("-"))
        return self._serve(offset)

    def _serve(self, offset):
        self.calls += 1
        if self.calls <= self.failures:
            raise urllib.error.URLError("temporary")
        return Response(self.data[offset:], 206 if offset else 200)


class DownloadTest(unittest.TestCase):
    def test_retries_with_backoff_then_succeeds(self):
        data = b"payload" * 100
        flaky, sleeps = Flaky(data, 2), []
        with tempfile.TemporaryDirectory() as tmp:
            path = download.download("https://x/y", Path(tmp) / "y", alg="sha256",
                                     expected=hashlib.sha256(data).hexdigest(), sleep=sleeps.append,
                                     opener=flaky.library, log=lambda *_: None)
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(len(sleeps), 2)
        self.assertLess(sleeps[0], sleeps[1] * 2 + 1)  # grows

    def test_wrong_hash_is_not_kept_and_gives_up(self):
        flaky = Flaky(b"data", 0)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(download.DownloadError):
                download.download("https://x/y", Path(tmp) / "y", alg="sha256", expected="0" * 64, attempts=3,
                                  sleep=lambda *_: None, opener=flaky.library, log=lambda *_: None)
            self.assertFalse((Path(tmp) / "y").exists())
        self.assertEqual(flaky.calls, 3)

    def test_not_found_is_not_retried(self):
        calls = []

        def opener(url, offset, timeout):
            calls.append(1)
            raise urllib.error.HTTPError(url, 404, "nf", {}, None)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(download.DownloadError):
                download.download("https://x/y", Path(tmp) / "y", opener=opener, sleep=lambda *_: None, log=lambda *_: None)
        self.assertEqual(len(calls), 1)

    def test_consumer_copy_retries_too(self):
        data = b"abc" * 50
        flaky, sleeps = Flaky(data, 1), []
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "a"
            fetch_deps.http_get("https://x/a", dest, expected_sha256=hashlib.sha256(data).hexdigest(),
                                sleep=sleeps.append, opener=flaky.consumer, log=lambda *_: None)
            self.assertEqual(dest.read_bytes(), data)
        self.assertEqual(len(sleeps), 1)


if __name__ == "__main__":
    unittest.main()
