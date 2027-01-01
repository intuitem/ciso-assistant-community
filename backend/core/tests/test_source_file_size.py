from pathlib import Path

# Security scanners skip files over 256 KB, so a larger file goes unscanned.
MAX_BYTES = 256 * 1024
BACKEND = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", "node_modules", "__pycache__"}


def test_no_python_file_exceeds_the_scanner_limit():
    too_big = [
        f"{path.relative_to(BACKEND)} ({path.stat().st_size // 1024} KB)"
        for path in BACKEND.rglob("*.py")
        if not SKIP_DIRS.intersection(path.parts) and path.stat().st_size > MAX_BYTES
    ]
    assert not too_big, f"Split these files below 256 KB: {too_big}"
