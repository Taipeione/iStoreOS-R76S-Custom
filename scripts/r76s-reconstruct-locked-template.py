#!/usr/bin/env python3
"""Reconstruct and verify the pinned FriendlyELEC template used by CI.

The repository stores only fixed-size parts of the locally verified official
archive.  This tool refuses missing, extra, reordered, or hash-mismatched
inputs and never extracts or writes to a device.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    lock_path = args.lock.resolve()
    root = lock_path.parent.parent
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    source = lock["ci_source"]
    parts_dir = (root / source["directory"]).resolve()
    if root not in parts_dir.parents and parts_dir != root:
        raise SystemExit("CI parts directory escapes repository")
    parts = sorted(parts_dir.glob("part-*"))
    if not parts or any(not p.is_file() for p in parts):
        raise SystemExit("locked CI template parts are missing")
    for part in parts:
        if part.stat().st_size > int(source["chunk_bytes"]):
            raise SystemExit(f"chunk exceeds locked size: {part.name}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("wb") as target:
        for part in parts:
            with part.open("rb") as source_stream:
                for block in iter(lambda: source_stream.read(1024 * 1024), b""):
                    target.write(block)
    actual = digest(args.output)
    expected = lock["sha256"]
    if actual != expected:
        raise SystemExit(f"template SHA256 mismatch: {actual} != {expected}")
    print(f"LOCKED_TEMPLATE_SHA256={actual}")
    print(f"LOCKED_TEMPLATE_PARTS={len(parts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
