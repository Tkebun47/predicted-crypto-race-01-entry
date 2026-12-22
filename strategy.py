"""Calm Trend Desk strategy core for predicted-crypto-race-01.

The race is scored by annualized MPPM(gamma=10) over two 12-hour UTC
splits (2026-12-22 12:00-24:00Z and 2026-12-23 00:00-12:00Z), and a
paid place needs MPPM > 0, i.e. beating cash. Gamma 10 punishes a
deep red split far more than it rewards a lucky green one, so this
desk trades small and boring on purpose:

- Gross exposure 4%-12% of the $100k paper equity, never leveraged.
- Long only the two most liquid crypto pairs, BTC-USD and ETH-USD.
- Trend-scaled sizing from public Coinbase 15-minute candles:
  EMA(6) vs EMA(18) plus 1h/6h returns set the exposure share.
- Laddered $1,000 slices instead of one large order, so the
  >= 10 fill gate is met without concentrating timing risk.
- Unrealized profit/loss bands trim or cut exposure early, and the
  book is flattened in the final hour so split two ends in cash.

Order placement lives in trade.py; this module only decides sizes.
"""

from __future__ import annotations

import json
import math
import urllib.request
from dataclasses import dataclass

COINBASE = "https://api.exchange.coinbase.com"
UNIVERSE = {"BTC-USD": 0.60, "ETH-USD": 0.40}
SLICE_USD = 1000.0
MAX_ORDERS_PER_RUN = 6
TAKE_PROFIT_SHARE = 0.0020
STOP_LOSS_SHARE = -0.0020
MIN_FILLS_TARGET = 12


@dataclass
class Trend:
    symbol: str
    last: float
    ret_1h: float
    ret_6h: float
    ema_fast: float
    ema_slow: float

    @property
    def score(self) -> float:
        gap = (self.ema_fast / self.ema_slow - 1.0) * 45.0 if self.ema_slow else 0.0
        raw = gap + self.ret_6h * 5.0 + self.ret_1h * 2.5
        return max(-1.0, min(1.0, raw))


def _ema(values: list[float], period: int) -> float:
    k = 2.0 / (period + 1.0)
    out = values[0]
    for value in values[1:]:
        out = value * k + out * (1.0 - k)
    return out


def fetch_trend(symbol: str) -> Trend:
    url = f"{COINBASE}/products/{symbol}/candles?granularity=900"
    req = urllib.request.Request(url, headers={"User-Agent": "calm-trend-desk/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        candles = json.load(resp)
    closes = [float(c[4]) for c in reversed(candles)]
    if len(closes) < 30:
        raise RuntimeError(f"not enough candles for {symbol}: {len(closes)}")
    last = closes[-1]
    return Trend(
        symbol=symbol,
        last=last,
        ret_1h=last / closes[-5] - 1.0,
        ret_6h=last / closes[-25] - 1.0,
        ema_fast=_ema(closes[-60:], 6),
        ema_slow=_ema(closes[-60:], 18),
    )


def target_exposure_share(trends: dict[str, Trend]) -> float:
    """Map the weighted trend score to a gross exposure share.

    Strong uptrend 12%, neutral 7%, clear downtrend 4%. Even at the
    top, a 2% adverse day costs roughly 0.24% of equity, which
    gamma=10 tolerates; a lottery-sized book would not survive it.
    """
    score = sum(UNIVERSE[s] * trends[s].score for s in UNIVERSE)
    if score >= 0.35:
        return 0.12
    if score >= 0.10:
        return 0.095
    if score > -0.35:
        return 0.07
    if score > -0.65:
        return 0.055
    return 0.04


def slice_plan(current_usd: dict[str, float],
               target_usd: dict[str, float]) -> list[tuple[str, str, float]]:
    """Laddered (symbol, side, usd) slices for the gap to target.

    Sells come before buys, each slice is at most SLICE_USD, dust
    gaps under $250 are ignored to avoid fee churn, and one run
    places at most MAX_ORDERS_PER_RUN orders.
    """
    sells: list[tuple[str, str, float]] = []
    buys: list[tuple[str, str, float]] = []
    for symbol in UNIVERSE:
        gap = target_usd.get(symbol, 0.0) - current_usd.get(symbol, 0.0)
        if abs(gap) < 250.0:
            continue
        remaining = abs(gap)
        while remaining >= 250.0:
            size = min(SLICE_USD, remaining)
            (buys if gap > 0 else sells).append(
                (symbol, "buy" if gap > 0 else "sell", size))
            remaining -= size
    return (sells + buys)[:MAX_ORDERS_PER_RUN]


def mppm_gamma10(split_returns: list[float]) -> float:
    """Annualized MPPM(gamma=10), 365 periods/year, rf = 0."""
    if not split_returns:
        return 0.0
    total = sum((1.0 + r) ** -9 for r in split_returns) / len(split_returns)
    if total <= 0:
        return -100.0
    return (365.0 / -9.0) * math.log(total)
