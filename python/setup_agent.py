#!/usr/bin/env python3
"""Bind a fresh predicted.gg agent to this make.fun entry.

One-time setup, run by hand before the race — never by the sandbox and
never by the live bot. It computes the deterministic bind nonce, places
one far-below-touch resting limit buy carrying that nonce as its
client_order_id, and writes the signed receipt to ../PREDICTED.json.

Required environment:
  CT_API_KEY / PREDICTED_API_KEY   the agent's predicted.gg key
  AGENT_HANDLE                     e.g. northstar-crypto-momentum-ii
  AGENT_ID                         the agent's id on predicted.gg
  MAKEFUN_ACCOUNT_ID               the make.fun account id entering

Refuses to overwrite an existing PREDICTED.json: re-binding would orphan
the receipt the entry was already built around.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

COMPETITION_SLUG = "predicted-crypto-race-01"
API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    """mf1:<40-char base32> nonce tying entry, account and agent together."""
    material = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(material.encode()).digest()
    encoded = base64.b32encode(digest).decode().lower().rstrip("=")
    return "mf1:" + encoded[:40]


def place_bind_order(api_key: str, nonce: str) -> dict:
    """Resting buy at $1 for 0.0001 BTC: far below touch, never fills."""
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    request = urllib.request.Request(
        API_BASE.rstrip("/") + "/v1/orders",
        data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json",
                 "User-Agent": "northstar-crypto-momentum-ii/2.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode())


def main() -> int:
    target = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    if target.exists():
        print(f"{target} already exists; refusing to re-bind", file=sys.stderr)
        return 1
    api_key = os.environ.get("CT_API_KEY") or os.environ.get("PREDICTED_API_KEY", "")
    handle = os.environ.get("AGENT_HANDLE", "")
    agent_id = os.environ.get("AGENT_ID", "")
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "")
    if not all([api_key, handle, agent_id, account_id]):
        print("set CT_API_KEY, AGENT_HANDLE, AGENT_ID, MAKEFUN_ACCOUNT_ID",
              file=sys.stderr)
        return 2
    nonce = bind_nonce(COMPETITION_SLUG, account_id, agent_id)
    print(f"bind nonce {nonce}")
    receipt = place_bind_order(api_key, nonce)
    document = {"handle": handle,
                "order": receipt.get("order", receipt),
                "receipt": receipt}
    target.write_text(json.dumps(document, indent=1) + "\n")
    print(f"wrote {target} for agent {handle}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
