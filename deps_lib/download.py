"""Downloads with retries, backoff, resume and hash verification before use."""
from __future__ import annotations

import hashlib
import http.client
import os
import random
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path


def hash_file(path: Path | str, alg: str = "sha256") -> str:
    h = hashlib.new(alg)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class DownloadError(RuntimeError):
    pass


def _open(url: str, offset: int, timeout: float):
    request = urllib.request.Request(url, headers={"User-Agent": "prism-rt-deps"})
    if offset:
        request.add_header("Range", f"bytes={offset}-")
    return urllib.request.urlopen(request, timeout=timeout)


def download(url: str, dest: Path | str, *, alg: str | None = None, expected: str | None = None,
             expected_size: int | None = None,
             attempts: int = 5, base_delay: float = 2.0, max_delay: float = 60.0, timeout: float = 60.0,
             sleep=time.sleep, opener=_open, log=print) -> Path:
    """Fetches url into dest (through dest.part, resumed after a failure).

    Attempts are spaced by exponential backoff with jitter. When `expected` is given the
    digest is checked before the file is moved into place; a mismatch discards the file and
    counts as a failed attempt (a truncated body looks like one).
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            offset = part.stat().st_size if part.exists() else 0
            response = opener(url, offset, timeout)
            status = getattr(response, "status", 200)
            if offset and status != 206:
                offset = 0  # the server ignored the range: start over
            mode = "ab" if offset else "wb"
            with response, open(part, mode) as out:
                shutil.copyfileobj(response, out, 1 << 20)
            size = part.stat().st_size
            if expected_size is not None and size < expected_size:
                raise DownloadError(f"{url}: got {size} of {expected_size} bytes (kept for the next attempt)")
            if expected_size is not None and size > expected_size:
                part.unlink(missing_ok=True)
                raise DownloadError(f"{url}: {size} bytes, expected {expected_size}")
            if expected is not None:
                got = hash_file(part, alg or "sha256")
                if got.lower() != expected.lower():
                    part.unlink(missing_ok=True)
                    raise DownloadError(f"{url}: {alg} is {got}, expected {expected}")
            os.replace(part, dest)
            return dest
        except urllib.error.HTTPError as error:
            last = error
            if error.code == 416:  # the part is already complete or stale
                part.unlink(missing_ok=True)
            elif error.code in (400, 401, 403, 404, 410):
                raise DownloadError(f"{url}: HTTP {error.code}") from error
        except (urllib.error.URLError, OSError, DownloadError, TimeoutError, http.client.HTTPException) as error:
            last = error
        if attempt < attempts:
            delay = min(max_delay, base_delay * 2 ** (attempt - 1)) * (0.5 + random.random() / 2)
            log(f"download of {url} failed ({last}); attempt {attempt} of {attempts}, retrying in {delay:.1f}s")
            sleep(delay)
    raise DownloadError(f"{url}: gave up after {attempts} attempts: {last}")
