"""Sandbox entrypoint for predicted-crypto-race-01 (program/v1).

The grader sandbox has no network and no secrets. Its scored job is
to copy the bind-by-receipt file PREDICTED.json to
/output/PREDICTED.json, byte-identically on every run. Live trading
happens outside the sandbox via trade.py (see README.md).

Before publishing, the receipt is validated so a truncated or
mismatched bind file fails loudly here instead of scoring as an
unbound entry: the JSON must parse, name a handle, and carry an
order and a signed receipt that agree on agent, order and client
order id, with the order accepted in the crypto asset class.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def find_predicted() -> Path:
    candidates = [
        Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot")) / "PREDICTED.json",
        Path(__file__).resolve().parent / "PREDICTED.json",
        Path.cwd() / "PREDICTED.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def validate_bind(raw: bytes) -> None:
    """Raise ValueError unless raw is a coherent bind receipt."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"PREDICTED.json is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("PREDICTED.json must hold a JSON object")
    handle = data.get("handle")
    if not isinstance(handle, str) or not handle.strip():
        raise ValueError("PREDICTED.json names no agent handle")
    order = data.get("order")
    receipt = data.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise ValueError("PREDICTED.json needs both order and receipt objects")
    if order.get("status") != "accepted":
        raise ValueError(f"bind order is not accepted: {order.get('status')!r}")
    if order.get("asset_class") != "crypto":
        raise ValueError(
            f"bind order asset_class is not crypto: {order.get('asset_class')!r}")
    for field in ("agent_id", "client_order_id"):
        if not order.get(field) or order.get(field) != receipt.get(field):
            raise ValueError(f"order and receipt disagree on {field}")
    if not order.get("id") or order.get("id") != receipt.get("order_id"):
        raise ValueError("order and receipt disagree on order_id")
    if not receipt.get("signature") or not receipt.get("body_hash"):
        raise ValueError("receipt is unsigned: signature/body_hash missing")
    for field in ("seq", "event_seq"):
        if order.get(field) is None or order.get(field) != receipt.get(field):
            raise ValueError(f"order and receipt disagree on {field}")


def publish(raw: bytes, output_dir: Path) -> Path:
    """Write raw to output_dir/PREDICTED.json atomically.

    The bytes land in a staging file in the same directory first and
    are renamed over the target, so a reader never sees a partial
    receipt; the published file is then read back and compared
    byte for byte with the validated source.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "PREDICTED.json"
    staging = output_dir / ".PREDICTED.json.staging"
    try:
        staging.write_bytes(raw)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    if target.read_bytes() != raw:
        raise ValueError("published PREDICTED.json differs from the source")
    return target


def main() -> int:
    src = find_predicted()
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        raw = src.read_bytes()
        validate_bind(raw)
        publish(raw, output_dir)
    except (OSError, ValueError) as exc:
        print(f"PREDICTED.json could not be published from {src}: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
