"""Read every file under the given folders once, many at a time.

On a hosted Windows runner the Python installation sits on a disk whose first
read of each file is slow. PyInstaller opens about a thousand Tcl/Tk files one
after another, so it pays that delay a thousand times in a row — measured
between one second and eighteen for the same work. Reading them in parallel
beforehand takes about a second and a half, and PyInstaller then finds them in
memory.

This changes when files are read and nothing else. It writes nothing, and a
file it cannot read is left for PyInstaller to complain about.

    python scripts/warm_file_cache.py FOLDER [FOLDER ...]
"""

from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

READERS = 32


def files_under(folders: list[str]) -> list[str]:
    return [os.path.join(where, name)
            for folder in folders
            for where, _, names in os.walk(folder)
            for name in names]


def read_size(path: str) -> int:
    """Bytes read from `path`, or 0 when it cannot be opened."""
    try:
        with open(path, "rb") as handle:
            return len(handle.read())
    except OSError:
        return 0


def main() -> int:
    started = time.perf_counter()
    paths = files_under(sys.argv[1:])
    with ThreadPoolExecutor(READERS) as pool:
        total = sum(pool.map(read_size, paths))
    print(f"{len(paths)} files, {total / 1e6:.1f} MB, "
          f"{time.perf_counter() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
