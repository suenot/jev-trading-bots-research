"""Build a jevtrade CSV from observed warehouse L2 and completed candles.

Run this on server1. No market data is copied to the laptop. A candle's close
and all book updates through that close become visible only at its close time.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow.parquet as pq

from warehouse_data import DEFAULT_ROOT, gaps, read_candles


COLUMNS = ["seq", "ts", "symbol", "bid", "ask", "last", "volume", "bid_size", "ask_size"]


def _utc(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamps need a UTC offset or Z")
    return result.astimezone(timezone.utc)


def _initial_snapshot(directory: Path, start_ms: int):
    selected = None
    for path in sorted(directory.glob("??_snapshot.parquet.zst")):
        table = pq.read_table(path)
        if not table.num_rows:
            continue
        stamp = int(table["ts"][0].as_py())
        if stamp <= start_ms and (selected is None or stamp > selected[0]):
            selected = (stamp, path, table)
    if selected is None:
        raise ValueError("no L2 snapshot at or before the first completed candle")
    return selected


def _delta_paths(directory: Path, first_hour: int, last_hour: int):
    result = []
    for hour in range(first_hour, last_hour + 1):
        stem = f"{hour:02d}_delta.parquet.zst"
        files = list(directory.glob(stem + "*"))
        files.sort(key=lambda p: int(p.name[len(stem) + 1:]) if p.name != stem else -1)
        if not files:
            raise ValueError(f"missing L2 delta files for hour {hour:02d}")
        result.extend(files)
    return result


def _events(paths):
    for path in paths:
        parquet = pq.ParquetFile(path)
        for batch in parquet.iter_batches(
            batch_size=65536,
            columns=["event_time", "first_update_id", "final_update_id", "side", "price", "qty"],
        ):
            cols = [col.to_pylist() for col in batch.columns]
            yield from zip(*cols)


def export(root: Path, symbol: str, exchange: str, start: datetime, end: datetime, output: Path, last_source: str):
    if start.date() != (end - timedelta(milliseconds=1)).date():
        raise ValueError("one run must stay within one UTC day")
    candles = read_candles(root, symbol, start, end, exchange)
    expected = int((end - start).total_seconds() // 60)
    if len(candles) != expected or gaps(candles):
        raise ValueError(f"incomplete candle coverage: {len(candles)} of {expected} minutes")

    directory = root / symbol / "orderbook" / exchange / start.date().isoformat()
    if not directory.is_dir():
        raise ValueError(f"missing L2 directory: {directory}")
    first_close_ms = (int(candles.timestamp.iloc[0]) + 60) * 1000
    snapshot_ms, snapshot_path, snapshot = _initial_snapshot(directory, first_close_ms)
    snapshot_id = int(snapshot["last_update_id"][0].as_py())
    bids, asks = {}, {}
    for side, price, qty in zip(snapshot["side"].to_pylist(), snapshot["price"].to_pylist(), snapshot["qty"].to_pylist()):
        (bids if side == "bid" else asks)[float(price)] = float(qty)

    paths = _delta_paths(directory, int(snapshot_path.name[:2]), end.hour)
    event_iter = iter(_events(paths))
    event = next(event_iter, None)
    seen_id = snapshot_id
    applied = 0
    id_gaps = 0
    id_gap_examples = []
    time_reversals = 0
    previous_event_ms = snapshot_ms
    previous_group = None
    crossed = 0
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    with tmp.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for seq, row in enumerate(candles.itertuples(index=False)):
            close_ms = (int(row.timestamp) + 60) * 1000
            while event is not None and int(event[0]) <= close_ms:
                event_time, first_id, final_id, side, price, qty = event
                if int(final_id) > snapshot_id and int(event_time) >= snapshot_ms:
                    group = (int(first_id), int(final_id))
                    if group != previous_group:
                        if int(first_id) > seen_id + 1:
                            id_gaps += 1
                            if len(id_gap_examples) < 10:
                                id_gap_examples.append({
                                    "event_time_ms": int(event_time),
                                    "previous_final_update_id": seen_id,
                                    "next_first_update_id": int(first_id),
                                    "missing_update_ids": int(first_id) - seen_id - 1,
                                })
                        previous_group = group
                    if int(event_time) < previous_event_ms:
                        time_reversals += 1
                    previous_event_ms = int(event_time)
                    book = bids if side == "bid" else asks
                    if float(qty) <= 0:
                        book.pop(float(price), None)
                    else:
                        book[float(price)] = float(qty)
                    seen_id = max(seen_id, int(final_id))
                    applied += 1
                event = next(event_iter, None)
            if not bids or not asks:
                raise ValueError(f"empty L2 side at {close_ms}")
            bid, ask = max(bids), min(asks)
            if bid >= ask:
                crossed += 1
                raise ValueError(f"crossed book at {close_ms}: {bid} >= {ask}")
            writer.writerow({
                "seq": seq, "ts": close_ms / 1000, "symbol": symbol,
                "bid": bid, "ask": ask,
                "last": (bid + ask) / 2 if last_source == "book_mid" else float(row.close),
                "volume": float(row.volume), "bid_size": bids[bid], "ask_size": asks[ask],
            })
    if id_gaps or time_reversals:
        tmp.unlink()
        raise ValueError(f"L2 continuity failed: {id_gaps} update ID gaps, {time_reversals} time reversals; examples: {id_gap_examples}")
    tmp.replace(output)
    return {
        "symbol": symbol, "exchange": exchange, "start": start.isoformat(), "end": end.isoformat(),
        "rows": len(candles), "snapshot": str(snapshot_path), "snapshot_id": snapshot_id,
        "last_update_id": seen_id, "delta_files": [str(p) for p in paths],
        "applied_level_updates": applied, "crossed_books": crossed,
        "update_id_gaps": id_gaps, "update_id_gap_examples": id_gap_examples,
        "event_time_reversals": time_reversals,
        "input_candles": str(root / symbol / "klines_1m" / exchange),
        "last_source": last_source, "output": str(output),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--exchange", default="bybit")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--last-source", choices=("book_mid", "candle_close"), default="book_mid")
    args = parser.parse_args()
    meta = export(args.root, args.symbol, args.exchange, _utc(args.start), _utc(args.end), args.output, args.last_source)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
