"""Sandbox entrypoint for predicted-crypto-race-01 (program/v1).

The grader sandbox has no network and no secrets. Its scored job is
to copy the bind-by-receipt file PREDICTED.json to
/output/PREDICTED.json, byte-identically on every run. Live trading
happens outside the sandbox via trade.py (see README.md).
"""

from __future__ import annotations

import os
import shutil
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


def main() -> int:
    src = find_predicted()
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, output_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"PREDICTED.json could not be copied from {src}: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
