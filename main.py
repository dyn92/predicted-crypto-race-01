"""Northstar Crypto Momentum II sandbox entrypoint (predicted-crypto-race-01).

The make.fun grading sandbox is offline with env_secrets: false, so this
program does exactly one thing: validate the bind-by-receipt file and copy
it to /output/PREDICTED.json, where the scorer reads the agent handle and
the signed resting-order receipt. Live paper trading runs outside the
sandbox (python/main.py) against api.predicted.gg.
"""

import json
import os
import shutil
import sys
from pathlib import Path


def load_bind(path: Path) -> dict:
    """Read PREDICTED.json and sanity-check its shape before copying."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    handle = doc.get("handle")
    order = doc.get("order") or {}
    receipt = doc.get("receipt") or {}
    if not handle or not isinstance(handle, str):
        raise ValueError("PREDICTED.json: missing agent handle")
    nonce = str(order.get("client_order_id", ""))
    if not nonce.startswith("mf1:") or len(nonce) != 44:
        raise ValueError("PREDICTED.json: bind nonce malformed")
    if not receipt.get("order_id") and not order.get("id"):
        raise ValueError("PREDICTED.json: receipt has no order id")
    return doc


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    try:
        doc = load_bind(src)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"bind file rejected: {exc}", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, output_dir / "PREDICTED.json")
    print(f"bound agent {doc['handle']} -> /output/PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
