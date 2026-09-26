"""Audit minute-candle continuity on server1 without copying market data."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from warehouse_data import DEFAULT_ROOT, candle_files


def scan_symbol(root: Path, symbol: str):
    files = candle_files(root, symbol)
    previous = None
    count = 0
    gaps = []
    duplicates = 0
    reversals = 0
    first = None
    last = None
    months = []
    for path in files:
        month_rows = 0
        month_first = None
        month_last = None
        for batch in pq.ParquetFile(path).iter_batches(batch_size=65536, columns=["timestamp"]):
            for raw in batch.column(0).to_pylist():
                stamp = int(raw)
                if first is None:
                    first = stamp
                if month_first is None:
                    month_first = stamp
                if previous is not None:
                    delta = stamp - previous
                    if delta > 60:
                        gaps.append({"after": previous, "before": stamp, "missing_minutes": delta // 60 - 1})
                    elif delta == 0:
                        duplicates += 1
                    elif delta < 0:
                        reversals += 1
                    elif delta != 60:
                        raise ValueError(f"{symbol}: non-minute timestamp delta {delta}")
                previous = stamp
                last = stamp
                month_last = stamp
                month_rows += 1
                count += 1
        months.append({"file": path.name, "rows": month_rows, "first": month_first, "last": month_last})
    def iso(stamp):
        return datetime.fromtimestamp(stamp, timezone.utc).isoformat() if stamp is not None else None
    return {
        "symbol": symbol, "files": len(files), "rows": count,
        "first": iso(first), "last": iso(last),
        "gaps": [{**item, "after_utc": iso(item["after"]), "before_utc": iso(item["before"])} for item in gaps],
        "duplicates": duplicates, "reversals": reversals,
        "months": months,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+", help="Warehouse symbols")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {"root": str(args.root), "symbols": {s: scan_symbol(args.root, s) for s in args.symbols}}
    payload = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload)
    print(json.dumps({s: {k: value for k, value in data.items() if k != "months"}
                      for s, data in report["symbols"].items()}, indent=2))


if __name__ == "__main__":
    main()
