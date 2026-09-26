"""Adapt jev_stock's 30-bar technical classifier to closed UTC crypto days.

Run on server1, reading only its existing warehouse. The upstream feature
calculator, Jev transport/parser, and outcome labels are reused. Hong Kong
stock wording and unavailable fundamentals are excluded from the request.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from warehouse_data import DEFAULT_ROOT, gaps, read_candles


def utc(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("dates need an explicit UTC offset or Z")
    return result.astimezone(timezone.utc)


def daily_bars(root: Path, symbol: str, start: datetime, end: datetime, Bar, allow_gaps: bool):
    frame = read_candles(root, symbol, start, end)
    expected = int((end - start).total_seconds() / 60)
    if not allow_gaps and (len(frame) != expected or gaps(frame)):
        raise ValueError(f"{symbol}: incomplete one-minute coverage: {len(frame)} of {expected}")
    frame = frame.copy()
    frame["day"] = frame.timestamp.map(lambda value: datetime.fromtimestamp(value, timezone.utc).date())
    days = frame.groupby("day", sort=True).agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"), volume=("volume", "sum"), rows=("close", "size"),
    )
    if not allow_gaps and not (days.rows == 1440).all():
        raise ValueError(f"{symbol}: at least one UTC day lacks 1440 bars")
    days = days[days.rows == 1440]
    return [Bar(day, float(row.open), float(row.high), float(row.low),
                float(row.close), float(row.volume), {}) for day, row in days.iterrows()]


def crypto_features(window, upstream_features):
    data = upstream_features(window)
    # The original stock annualization uses 252 trading sessions; crypto trades daily.
    key = "realized_vol_20d_annualized_pct"
    data[key] = round(data[key] * math.sqrt(365 / 252), 4)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--history-start", default="2025-09-01T00:00:00Z")
    parser.add_argument("--first-as-of", default="2025-10-01")
    parser.add_argument("--last-as-of", default="2025-11-20")
    parser.add_argument("--threshold-pct", type=float, default=1.0)
    parser.add_argument("--allow-gaps", action="store_true", help="Skip incomplete days and 30-day windows crossing gaps")
    parser.add_argument("--coverage-only", action="store_true", help="Print eligible sample count without calling Jev")
    parser.add_argument("--api-attempts", type=int, default=8, help="Retries for transient Jev HTTP/network failures")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.threshold_pct < 100:
        parser.error("threshold must be between zero and 100 percent")
    if args.api_attempts < 1:
        parser.error("api-attempts must be positive")

    sys.path.insert(0, str(args.project.resolve()))
    from jev_hk_predict import Bar, WINDOW, bar_records, call_jev, features, label_for_return

    first, last = date.fromisoformat(args.first_as_of), date.fromisoformat(args.last_as_of)
    start = utc(args.history_start)
    end = datetime.combine(last + timedelta(days=2), datetime.min.time(), timezone.utc)
    symbols = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    raw_series = {symbol: daily_bars(args.root, symbol, start, end, Bar, args.allow_gaps)
                  for symbol in symbols}
    common_dates = set.intersection(*(set(bar.day for bar in bars) for bars in raw_series.values()))
    dates = sorted(common_dates)
    series = {}
    for symbol, bars in raw_series.items():
        mapping = {bar.day: bar for bar in bars}
        series[symbol] = [mapping[day] for day in dates]
    if not args.allow_gaps and any(len(raw_series[symbol]) != len(dates) for symbol in symbols):
        raise ValueError("daily dates differ between symbols")
    requested = (last - first).days + 1
    indices = [i for i, day in enumerate(dates[:-1])
               if first <= day <= last and i >= WINDOW - 1
               and (day - dates[i - WINDOW + 1]).days == WINDOW - 1
               and (dates[i + 1] - day).days == 1]
    if not indices or indices[0] < WINDOW - 1:
        raise ValueError("insufficient warmup or empty evaluation window")
    if args.coverage_only:
        print(json.dumps({"requested_as_of_days": requested, "eligible_samples": len(indices),
                          "skipped_as_of_days": requested - len(indices),
                          "first_eligible": dates[indices[0]].isoformat(),
                          "last_eligible": dates[indices[-1]].isoformat(),
                          "full_days_per_symbol": {s: len(raw_series[s]) for s in symbols}}, indent=2))
        return
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if not key:
        raise ValueError("TYPESAFE_API_KEY is required")

    records = []
    checkpoint = args.output.with_suffix(".jsonl")
    if checkpoint.exists():
        records = [json.loads(line) for line in checkpoint.read_text().splitlines() if line.strip()]
    done = {record["as_of"] for record in records}
    for index in indices:
        as_of = dates[index].isoformat()
        if as_of in done:
            continue
        target = series["BTCUSDT"][index - WINDOW + 1:index + 1]
        references = {symbol: series[symbol][index - WINDOW + 1:index + 1]
                      for symbol in symbols[1:]}
        state = {
            "market": "crypto spot", "symbol": "BTCUSDT", "quote_currency": "USDT",
            "as_of_utc_day": as_of, "as_of_close": target[-1].close,
            "history_window_closed_utc_days": WINDOW,
            "data_source": str(args.root),
            "target": {"computed_indicators": crypto_features(target, features),
                       "history_oldest_to_newest": bar_records(target)},
            "reference_assets": {
                symbol: {"computed_indicators": crypto_features(window, features),
                         "history_oldest_to_newest": bar_records(window)}
                for symbol, window in references.items()
            },
            "fundamentals": {"available": False, "reason": "No point-in-time fundamentals in warehouse"},
        }
        threshold = args.threshold_pct
        payload = {
            "model": "jev-latest", "state": state,
            "questions": {"direction_day_1": {
                "type": "choice",
                "instructions": (
                    f"Using only information through the close of {as_of} UTC, forecast "
                    "BTCUSDT's next completed UTC day's close-to-close direction. "
                    "Select the most likely outcome."
                ),
                "criteria": {
                    "up": f"Next UTC daily close-to-close return is greater than +{threshold}%.",
                    "flat": f"Return is between -{threshold}% and +{threshold}%, inclusive.",
                    "down": f"Return is less than -{threshold}%.",
                },
            }},
        }
        # Reuse upstream call_jev, which expects this state field for its parser.
        payload["state"]["forecast_horizon_trading_sessions"] = 1
        payload["state"]["as_of"] = as_of
        for attempt in range(1, args.api_attempts + 1):
            try:
                forecast = call_jev(payload, key)
                break
            except (RuntimeError, OSError) as exc:
                transient = (isinstance(exc, OSError)
                             or re.search(r"HTTP (?:429|5\d\d)\b", str(exc))
                             or "无法连接 JEV API" in str(exc))
                if not transient or attempt == args.api_attempts:
                    raise
                delay = min(2 ** (attempt - 1), 30)
                print(f"{as_of}: transient Jev failure; retry {attempt}/{args.api_attempts} in {delay}s", flush=True)
                time.sleep(delay)
        tomorrow = series["BTCUSDT"][index + 1]
        change = tomorrow.close / target[-1].close - 1
        record = {
            "as_of": as_of, "target_day": tomorrow.day.isoformat(),
            "actual_return_pct": round(change * 100, 6),
            "actual": label_for_return(change, threshold / 100),
            "forecast": forecast["forecasts"][0], "model": forecast["model"],
            "usage": forecast["usage"],
        }
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        with checkpoint.open("a") as handle:
            handle.write(json.dumps(record) + "\n")
        records.append(record)
        print(f"{as_of}: {record['forecast']['prediction']} / {record['actual']}", flush=True)

    classes = ("up", "flat", "down")
    accuracy = sum(r["forecast"]["prediction"] == r["actual"] for r in records) / len(records)
    brier = sum(sum((r["forecast"]["probabilities"][c] - (r["actual"] == c)) ** 2
                    for c in classes) for r in records) / len(records)
    counts = {c: sum(r["actual"] == c for r in records) for c in classes}
    tokens = sum((r.get("usage") or {}).get("input_tokens", 0) for r in records)
    result = {
        "project": "sosopop/jev_stock", "commit": args.commit,
        "adaptation": "Upstream 30-bar technical features, Jev call/parser, and labels; UTC crypto days; BTC target, ETH/SOL references; no stock/fundamental context",
        "source_root": str(args.root), "symbols": symbols,
        "window": {"history_start": start.isoformat(), "first_as_of": first.isoformat(),
                   "last_as_of": last.isoformat(), "threshold_pct": threshold,
                   "allow_gaps": args.allow_gaps, "requested_as_of_days": requested,
                   "skipped_as_of_days": requested - len(indices)},
        "sample_count": len(records), "accuracy": accuracy, "multiclass_brier": brier,
        "actual_class_counts": counts,
        "majority_class_accuracy": max(counts.values()) / len(records),
        "input_tokens": tokens, "estimated_cost_usd": tokens * 0.042 / 1_000_000,
        "records": records,
    }
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, indent=2))


if __name__ == "__main__":
    main()
