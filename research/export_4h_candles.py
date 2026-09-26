"""Export complete UTC 4h OHLC candles from server1 warehouse for a native bot replay."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from warehouse_data import DEFAULT_ROOT, gaps, read_candles


def utc(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("date needs UTC offset or Z")
    return result.astimezone(timezone.utc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--bases", default="BTC,ETH,SOL", help="Comma-separated base assets")
    parser.add_argument("--execution-delay-minutes", type=int, default=0,
                        help="Use that minute's open within each 4h bar as the simulated execution price")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 <= args.execution_delay_minutes < 240:
        parser.error("execution-delay-minutes must be between 0 and 239")
    start, end = utc(args.start), utc(args.end)
    if int(start.timestamp()) % 14400 or int(end.timestamp()) % 14400:
        parser.error("start/end must align with 4h UTC boundaries")
    expected = int((end - start).total_seconds() / 60)
    result = {"source_root": str(args.root), "start": start.isoformat(), "end": end.isoformat(),
              "execution_delay_minutes": args.execution_delay_minutes, "series": {}}
    bases = tuple(base.strip().upper() for base in args.bases.split(",") if base.strip())
    if not bases:
        parser.error("at least one base asset is required")
    for base in bases:
        symbol = base + "USDT"
        frame = read_candles(args.root, symbol, start, end)
        if len(frame) != expected or gaps(frame):
            raise ValueError(f"{symbol}: incomplete 1m coverage: {len(frame)} of {expected}")
        frame = frame.copy()
        frame["bucket"] = frame.timestamp // 14400
        grouped = frame.groupby("bucket", sort=True).agg(
            open=("open", "first"), high=("high", "max"),
            low=("low", "min"), close=("close", "last"), rows=("close", "size"),
        )
        if len(grouped) != expected // 240 or not (grouped.rows == 240).all():
            raise ValueError(f"{symbol}: incomplete 4h buckets")
        if args.execution_delay_minutes:
            delayed = frame[(frame.timestamp % 14400) // 60 == args.execution_delay_minutes]
            if len(delayed) != len(grouped):
                raise ValueError(f"{symbol}: missing delayed execution minute")
            grouped["open"] = delayed.set_index("bucket")["open"]
        result["series"][base + "-USDT"] = [
            {"time": int(bucket * 14400 * 1000), "open": float(row.open),
             "high": float(row.high), "low": float(row.low), "close": float(row.close)}
            for bucket, row in grouped.iterrows()
        ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result))
    print(json.dumps({"symbols": list(result["series"]), "bars_per_symbol": expected // 240,
                      "output": str(args.output)}))


if __name__ == "__main__":
    main()
