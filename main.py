#!/usr/bin/env python3
"""Sandbox entrypoint for the predicted-crypto-race-01 entry.

The grading sandbox runs this file offline. Its only job is to hand the
bind-by-receipt file to the scorer: copy PREDICTED.json into /output,
byte for byte, so the signed receipt inside stays exactly as issued.
The live trading bot lives in python/main.py and runs on our own machine;
nothing here touches the network or any secret.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def find_bind_file() -> Path:
    """Locate PREDICTED.json wherever the sandbox mounted the repo."""
    candidates = [
        Path("/bot/PREDICTED.json"),
        Path(__file__).resolve().parent / "PREDICTED.json",
        Path.cwd() / "PREDICTED.json",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("PREDICTED.json not found next to the entrypoint")


def main() -> int:
    source = find_bind_file()
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    destination = out_dir / "PREDICTED.json"
    # Copy raw bytes: re-serialising JSON could change key order or spacing
    # and break the receipt digest the scorer checks.
    shutil.copyfile(source, destination)
    print(f"copied {source} -> {destination} ({destination.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
