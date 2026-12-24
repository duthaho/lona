#!/usr/bin/env python3
"""Report MEMORY.md utilization and date hygiene, without printing memory text."""

from __future__ import annotations

import datetime
import os
import re
import stat
import sys
from pathlib import Path

LIMIT = 2200
MAX_BYTES = 128 * 1024
DELIMITER = "\n§\n"


def check(directory):
    if any(path.is_symlink() for path in [directory, *directory.parents]):
        raise ValueError("unsafe_input")
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(
            "MEMORY.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError("unsafe_input")
            raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("unsafe_input")
    finally:
        os.close(dfd)
    # Mirror Hermes MemoryStore: universal newlines, stripped §-delimited entries.
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    entries = [entry.strip() for entry in text.split(DELIMITER) if entry.strip()]
    used = len(DELIMITER.join(entries))
    undated = 0
    for entry in entries:
        match = re.search(r"\((\d{4}-\d{2}-\d{2})\)$", entry)
        try:
            if match is None:
                raise ValueError("missing_date")
            datetime.date.fromisoformat(match[1])
        except ValueError:
            undated += 1
    return used, len(entries), undated


def main():
    used = entries = undated = 0
    rc = 2
    try:
        if len(sys.argv) != 2:
            raise ValueError("invalid_arguments")
        used, entries, undated = check(Path(sys.argv[1]))
        rc = int(used * 100 > LIMIT * 80 or undated != 0)
    except (OSError, ValueError):
        pass  # Never print a path, OS error or memory contents.
    print(
        f"usage={used}/{LIMIT} pct={used * 100 / LIMIT:.2f} entries={entries} undated={undated}"
    )
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
