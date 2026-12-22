"""Live race runner for Calm Trend Desk on predicted.gg (paper only).

Usage:
    python3 trade.py status    # account, positions, fills, tag ratio
    python3 trade.py open      # initial ladder toward the trend target
    python3 trade.py manage    # one cron-safe rebalance / risk pass
    python3 trade.py flatten   # sell every open position in slices

Safety properties:
- The API key is read from a file outside the repo
  ($PREDICTED_KEY_FILE, default ~/workspace/makefun/.predicted-crypto-race-01.key)
  and is never printed or committed.
- Every race order is tagged mf1.<commit8>.<n>; commit8 is the first
  8 hex chars of this repo's HEAD (or $COMMIT8) and n continues from
  the highest tag the venue already accepted, so cron re-runs never
  reuse an order id.
- Venue calls use a 60s read timeout. On a timeout the runner first
  looks the client_order_id up in the order list before deciding
  anything, so a slow-but-accepted order is never placed twice.
  A volume_cap rejection waits and retries once with the same tag,
  which the venue treats as an idempotency key.
- Each run re-reads account/positions/orders/fills and trades only
  the gap to target: re-running open/manage does not double up.
- manage flattens automatically from 2026-12-23T11:00:00Z, one hour
  before the 2026-12-23T12:00:00Z deadline, locking split two.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from strategy import (  # noqa: E402
    MIN_FILLS_TARGET,
    SLICE_USD,
    STOP_LOSS_SHARE,
    TAKE_PROFIT_SHARE,
    UNIVERSE,
    fetch_trend,
    slice_plan,
    target_exposure_share,
)

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
DEADLINE = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
FLATTEN_FROM = datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc)
TAG_RE = re.compile(r"^mf1\.([0-9a-f]{8})\.(\d+)$")


def load_key() -> str:
    path = Path(os.environ.get(
        "PREDICTED_KEY_FILE",
        str(Path.home() / "workspace/makefun/.predicted-crypto-race-01.key"),
    ))
    return path.read_text(encoding="utf-8").strip()


def handle() -> str:
    predicted = Path(__file__).resolve().parent / "PREDICTED.json"
    return json.loads(predicted.read_text(encoding="utf-8"))["handle"]


def commit8() -> str:
    env = os.environ.get("COMMIT8", "").strip()
    if re.fullmatch(r"[0-9a-f]{8}", env):
        return env
    repo = Path(__file__).resolve().parent
    out = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()[:8]


class Venue:
    def __init__(self, key: str) -> None:
        self.key = key

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(
            API + path, data=data, method=method,
            headers={
                "Authorization": f"Bearer {self.key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "calm-trend-desk/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:400]
            raise RuntimeError(f"HTTP {exc.code} {method} {path}: {body}") from exc

    def account(self) -> dict:
        return self.call("GET", "/v1/account")

    def positions(self) -> list[dict]:
        return self.call("GET", "/v1/positions").get("items", [])

    def orders(self) -> list[dict]:
        return self.call("GET", "/v1/orders?limit=200").get("items", [])

    def fills(self) -> list[dict]:
        return self.call("GET", "/v1/fills?limit=200").get("items", [])

    def find_order(self, client_order_id: str) -> dict | None:
        for order in self.orders():
            if order.get("client_order_id") == client_order_id:
                return order
        return None

    def place_market(self, client_order_id: str, symbol: str,
                     side: str, qty: float) -> dict:
        payload = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": f"{qty:.8f}",
            "time_in_force": "gtc",
        }
        for attempt in range(3):
            try:
                return self.call("POST", "/v1/orders", payload)
            except TimeoutError:
                # The order may still have landed: check before retry.
                time.sleep(5)
                found = self.find_order(client_order_id)
                if found is not None:
                    return {"order": found}
                if attempt == 2:
                    raise
            except RuntimeError as exc:
                if "volume_cap" in str(exc) and attempt < 2:
                    time.sleep(55)
                    continue
                raise
        raise RuntimeError("unreachable")


class Tagger:
    """Monotonic mf1.<commit8>.<n> counter seeded from accepted orders."""

    def __init__(self, venue: Venue) -> None:
        self.prefix = commit8()
        self.n = 0
        for order in venue.orders():
            match = TAG_RE.match(order.get("client_order_id", ""))
            if match and match.group(1) == self.prefix:
                self.n = max(self.n, int(match.group(2)))

    def next(self) -> str:
        self.n += 1
        return f"mf1.{self.prefix}.{self.n}"


def position_usd(venue: Venue, trends: dict) -> tuple[dict[str, float], dict[str, float]]:
    usd: dict[str, float] = {}
    qty: dict[str, float] = {}
    for pos in venue.positions():
        symbol = pos["symbol"]
        q = float(pos["qty"])
        mark = float(pos["mark_price"]) if pos.get("mark_price") else trends[symbol].last
        qty[symbol] = q
        usd[symbol] = q * mark
    return usd, qty


def execute(venue: Venue, tagger: Tagger,
            plan: list[tuple[str, str, float]],
            trends: dict, qty_held: dict[str, float]) -> list[str]:
    lines = []
    for symbol, side, usd in plan:
        price = trends[symbol].last
        qty = usd / price
        if side == "sell":
            qty = min(qty, qty_held.get(symbol, 0.0))
            if qty * price < 100.0:
                continue
        tag = tagger.next()
        accepted = venue.place_market(tag, symbol, side, qty)
        order = accepted.get("order", {})
        lines.append(
            f"{tag} {side} {symbol} ~${usd:,.0f} qty={qty:.8f} "
            f"status={order.get('status')} filled={order.get('filled_qty')} "
            f"avg={order.get('avg_fill_price')} fees={order.get('fees')}"
        )
        qty_held[symbol] = qty_held.get(symbol, 0.0) + (qty if side == "buy" else -qty)
    return lines


def rebalance(venue: Venue) -> list[str]:
    trends = {symbol: fetch_trend(symbol) for symbol in UNIVERSE}
    account = venue.account()
    equity = float(account["equity"])
    unrealized = float(account["unrealized_pnl"])
    share = target_exposure_share(trends)
    current_usd, qty_held = position_usd(venue, trends)

    exposure = sum(current_usd.values())
    note = f"trend target {share:.1%} of equity ${equity:,.0f}"
    if exposure > 0 and unrealized >= TAKE_PROFIT_SHARE * equity:
        share = min(share, (exposure * 2.0 / 3.0) / equity)
        note += f"; take-profit band hit (unrealized ${unrealized:,.0f}), trim 1/3"
    elif exposure > 0 and unrealized <= STOP_LOSS_SHARE * equity:
        share = min(share, (exposure * 0.5) / equity)
        note += f"; stop band hit (unrealized ${unrealized:,.0f}), cut 1/2"

    target_usd = {s: equity * share * w for s, w in UNIVERSE.items()}
    plan = slice_plan(current_usd, target_usd)

    fills = venue.fills()
    if not plan and len(fills) < MIN_FILLS_TARGET \
            and current_usd.get("ETH-USD", 0) >= SLICE_USD:
        plan = [("ETH-USD", "sell", SLICE_USD), ("BTC-USD", "buy", SLICE_USD)]
        note += f"; fill floor rotation ({len(fills)} fills < {MIN_FILLS_TARGET})"

    lines = [note,
             f"current { {k: round(v) for k, v in current_usd.items()} } "
             f"target { {k: round(v) for k, v in target_usd.items()} }"]
    if not plan:
        lines.append("no orders: already at target")
        return lines
    lines.extend(execute(venue, Tagger(venue), plan, trends, qty_held))
    return lines


def flatten(venue: Venue) -> list[str]:
    trends = {symbol: fetch_trend(symbol) for symbol in UNIVERSE}
    current_usd, qty_held = position_usd(venue, trends)
    plan: list[tuple[str, str, float]] = []
    for symbol, usd in current_usd.items():
        remaining = usd
        while remaining > 100.0:
            size = min(2500.0, remaining)
            plan.append((symbol, "sell", size))
            remaining -= size
    if not plan:
        return ["already flat"]
    return execute(venue, Tagger(venue), plan, trends, qty_held)


def status(venue: Venue) -> list[str]:
    account = venue.account()
    orders = venue.orders()
    fills = venue.fills()
    tagged = sum(1 for o in orders if TAG_RE.match(o.get("client_order_id", "")))
    lines = [
        f"handle={handle()} equity={account['equity']} cash={account['cash']} "
        f"realized={account['realized_pnl']} unrealized={account['unrealized_pnl']} "
        f"fees_total={account['fees_total']}",
        f"orders_accepted={len(orders)} tagged={tagged} "
        f"tag_ratio={tagged / len(orders):.2%}" if orders else "orders_accepted=0",
        f"fills={len(fills)}",
    ]
    for pos in venue.positions():
        lines.append(
            f"position {pos['symbol']} qty={pos['qty']} avg_cost={pos['avg_cost']} "
            f"mark={pos.get('mark_price')} unrealized={pos.get('unrealized_pnl')}"
        )
    for fill in fills[-12:]:
        lines.append(
            f"fill {fill['filled_at']} {fill['side']} {fill['symbol']} "
            f"qty={fill['qty']} price={fill['price']} fees={fill['fees']}"
        )
    return lines


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "status"
    venue = Venue(load_key())
    now = datetime.now(timezone.utc)
    if mode == "status":
        lines = status(venue)
    elif mode == "open":
        lines = rebalance(venue)
    elif mode == "manage":
        if now >= DEADLINE:
            lines = ["deadline passed: no trading"]
        elif now >= FLATTEN_FROM:
            lines = ["inside final hour: flattening"] + flatten(venue)
        else:
            lines = rebalance(venue)
    elif mode == "flatten":
        lines = flatten(venue)
    else:
        print(__doc__)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
