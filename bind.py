"""Bind-by-receipt helper: writes PREDICTED.json at the repo root.

Computes the deterministic nonce
    mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n<account>\\n<agent>"))[:40]
places one far-below-touch resting limit buy (BTC-USD, qty 0.0001,
limit_price 1, gtc) carrying that nonce as client_order_id, and
stores {handle, order, receipt} from the venue's signed response.
On a read timeout it looks the nonce up in the order list first, so
the bind order is never placed twice.

Environment:
    MAKEFUN_ACCOUNT_ID   make.fun account id (from the kit CLI status)
    PREDICTED_AGENT_ID   fresh predicted.gg agent id (agt_...)
    PREDICTED_HANDLE     fresh predicted.gg agent handle
    PREDICTED_KEY_FILE   path to the agent API key file (outside repo)
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
SLUG = "predicted-crypto-race-01"


def bind_nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(
        hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def call(method: str, path: str, key: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "calm-trend-desk/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        raise SystemExit(
            f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:400]}"
        ) from exc


def main() -> int:
    key_file = Path(os.environ.get(
        "PREDICTED_KEY_FILE",
        str(Path.home() / "workspace/makefun/.predicted-crypto-race-01.key"),
    ))
    key = key_file.read_text(encoding="utf-8").strip()
    nonce = bind_nonce(os.environ["MAKEFUN_ACCOUNT_ID"],
                       os.environ["PREDICTED_AGENT_ID"])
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
    try:
        accepted = call("POST", "/v1/orders", key, payload)
    except TimeoutError:
        time.sleep(5)
        orders = call("GET", "/v1/orders?limit=200", key).get("items", [])
        found = [o for o in orders if o.get("client_order_id") == nonce]
        if not found:
            raise SystemExit("bind POST timed out and no order found; retry bind")
        accepted = call("GET", f"/v1/orders/{found[0]['id']}", key)
    out = {
        "handle": os.environ["PREDICTED_HANDLE"],
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }
    path = Path(__file__).resolve().parent / "PREDICTED.json"
    path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path} handle={out['handle']} nonce={nonce} "
          f"order={accepted['order'].get('id')} "
          f"status={accepted['order'].get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
