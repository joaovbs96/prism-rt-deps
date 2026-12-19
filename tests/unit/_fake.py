"""Helpers: tiny fake component trees for the packaging and consumer tests."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def write(path: Path, text: str = "x", mode: int | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    if mode:
        path.chmod(mode)


def make_component(root: Path, name: str, files: dict[str, str]) -> Path:
    base = root / name
    for rel, text in files.items():
        write(base / rel, text.replace("@ROOT@", base.as_posix()))
    return base


def licence_files(*names: str) -> dict[str, str]:
    return {f"share/licenses/{n}/LICENSE": "licence" for n in names}
