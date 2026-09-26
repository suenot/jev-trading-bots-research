"""Read the existing server1 warehouse tree without copying historical data."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq


DEFAULT_ROOT = Path("/mnt/second/trender/backtests/data")


def _month_names(start: datetime, end: datetime):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield f"{year:04d}-{month:02d}.parquet"
        month += 1
        if month == 13:
            year, month = year + 1, 1


def candle_files(root: Path, symbol: str, exchange: str | None = None) -> list[Path]:
    directory = root / symbol / "klines_1m"
    if exchange:
        directory /= exchange
    return sorted(directory.glob("????-??.parquet"))


def read_candles(
    root: Path, symbol: str, start: datetime, end: datetime,
    exchange: str | None = None,
) -> pd.DataFrame:
    """Return only existing one-minute candles in [start, end), in UTC order."""
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("start/end must be timezone-aware and start < end")
    directory = root / symbol / "klines_1m"
    if exchange:
        directory /= exchange
    parts = []
    # Include the end month if end is not exactly its first minute.
    for name in _month_names(start, end):
        path = directory / name
        if path.is_file():
            parts.append(pq.read_table(path).to_pandas())
    if not parts:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    frame = pd.concat(parts, ignore_index=True)
    frame = frame[(frame.timestamp >= int(start.timestamp())) & (frame.timestamp < int(end.timestamp()))]
    return frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last").reset_index(drop=True)


def gaps(frame: pd.DataFrame) -> list[tuple[int, int]]:
    """Return pairs of adjacent timestamps separated by more than one minute."""
    if len(frame) < 2:
        return []
    ts = frame.timestamp.astype("int64")
    bad = ts.diff().gt(60)
    return [(int(ts.iloc[i - 1]), int(ts.iloc[i])) for i in bad[bad].index]


def coverage(root: Path, symbols: list[str]) -> dict:
    result = {"root": str(root), "symbols": {}}
    for symbol in symbols:
        base = root / symbol
        item = {"exists": base.is_dir(), "candles_1m": {}, "trades": {}, "orderbook": {}}
        if base.is_dir():
            candles = base / "klines_1m"
            sources = [("legacy", candles)] + [(p.name, p) for p in candles.iterdir() if p.is_dir()] if candles.is_dir() else []
            for name, directory in sources:
                files = sorted(directory.glob("????-??.parquet"))
                if files:
                    item["candles_1m"][name] = {"files": len(files), "first": files[0].name, "last": files[-1].name}
            for kind in ("trades", "orderbook"):
                directory = base / kind
                if not directory.is_dir():
                    continue
                for exchange_dir in sorted(p for p in directory.iterdir() if p.is_dir()):
                    if kind == "trades":
                        files = sorted(exchange_dir.glob("????-??-??.parquet"))
                        if files:
                            item[kind][exchange_dir.name] = {"files": len(files), "first": files[0].name, "last": files[-1].name}
                    else:
                        days = sorted(p for p in exchange_dir.iterdir() if p.is_dir())
                        if days:
                            item[kind][exchange_dir.name] = {"days": len(days), "first": days[0].name, "last": days[-1].name}
        result["symbols"][symbol] = item
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+", help="Warehouse symbol names, for example BTCUSDT")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--start", help="UTC ISO date/time for a one-minute continuity check")
    parser.add_argument("--end", help="UTC ISO date/time for a one-minute continuity check")
    parser.add_argument("--exchange", help="Candle exchange subdirectory; omit for legacy aggregate")
    args = parser.parse_args()
    result = coverage(args.root, args.symbols)
    if args.start or args.end:
        if not (args.start and args.end):
            parser.error("--start and --end must be given together")
        start = datetime.fromisoformat(args.start.replace("Z", "+00:00"))
        end = datetime.fromisoformat(args.end.replace("Z", "+00:00"))
        if start.tzinfo is None or end.tzinfo is None:
            parser.error("--start and --end need explicit UTC offsets (or Z)")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        for symbol in args.symbols:
            frame = read_candles(args.root, symbol, start, end, args.exchange)
            result["symbols"][symbol]["check"] = {
                "rows": len(frame), "gaps": gaps(frame)[:20],
                "first": int(frame.timestamp.iloc[0]) if len(frame) else None,
                "last": int(frame.timestamp.iloc[-1]) if len(frame) else None,
            }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
