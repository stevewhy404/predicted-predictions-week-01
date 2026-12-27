"""Bind-by-receipt helper (Python 3.13, stdlib only). DRY RUN by default.

Computes the deterministic bind nonce and shows the resting order that
would bind a fresh predicted.gg agent to this make.fun entry.  Nothing
is sent unless --execute is passed explicitly, with CT_API_KEY,
MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID and PREDICTED_AGENT_HANDLE set.
On execute it places one far-below-touch resting limit buy on BTC-USD
(qty 0.0001, limit 1, gtc, asset_class crypto; never fills) and writes
PREDICTED.json ({handle, order, receipt}) at the repository root.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SLUG = "predicted-predictions-week-01"


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest())
    return "mf1:" + encoded.decode("ascii").rstrip("=").lower()[:40]


def main(argv: list[str]) -> int:
    execute = "--execute" in argv
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "").strip()
    agent_id = os.environ.get("PREDICTED_AGENT_ID", "").strip()
    handle = os.environ.get("PREDICTED_AGENT_HANDLE", "").strip()
    if not (account_id and agent_id):
        print("set MAKEFUN_ACCOUNT_ID and PREDICTED_AGENT_ID "
              "(dry run still needs both to derive the nonce)", file=sys.stderr)
        return 2
    order = {
        "client_order_id": bind_nonce(SLUG, account_id, agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    if not execute:
        print("DRY RUN - would POST /v1/orders with:")
        print(json.dumps(order, indent=2))
        print("Re-run with --execute (and CT_API_KEY + PREDICTED_AGENT_HANDLE) "
              "only after the entrant approves binding.")
        return 0
    api_key = os.environ.get("CT_API_KEY", "").strip()
    if not api_key or not handle:
        print("--execute requires CT_API_KEY and PREDICTED_AGENT_HANDLE",
              file=sys.stderr)
        return 2
    base = (os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL")
            or "https://api.predicted.gg").rstrip("/")
    req = Request(f"{base}/v1/orders", data=json.dumps(order).encode(),
                  method="POST",
                  headers={"Accept": "application/json",
                           "Content-Type": "application/json",
                           "User-Agent": "predicted-predictions-week-01-bind",
                           "Authorization": f"Bearer {api_key}"})
    try:
        with urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}",
              file=sys.stderr)
        return 1
    if not isinstance(accepted.get("order"), dict) or \
            not isinstance(accepted.get("receipt"), dict):
        print("unexpected response: expected {order, receipt}", file=sys.stderr)
        return 1
    out = Path(__file__).resolve().parent.parent / "PREDICTED.json"
    out.write_text(json.dumps({"handle": handle, "order": accepted["order"],
                               "receipt": accepted["receipt"]}, indent=2) + "\n")
    print(f"wrote {out} for @{handle}, nonce {order['client_order_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
