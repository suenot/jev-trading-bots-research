"""Aggregate independent, integrity-checked Waxmell L2 replay windows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


NUMERIC = ("net_pnl", "gross_pnl", "fees", "turnover", "fills", "decisions",
           "expired", "errors", "input_tokens", "cost_usd")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    runs = [json.loads(path.read_text()) for path in args.results]
    runs.sort(key=lambda item: item["feed"]["start"])
    if any(a["feed"]["end"] > b["feed"]["start"] for a, b in zip(runs, runs[1:])):
        raise ValueError("windows overlap")
    if any(r["feed"].get("update_id_gaps", 0) or r["feed"].get("event_time_reversals", 0)
           or r["feed"].get("crossed_books", 0) for r in runs):
        raise ValueError("at least one L2 feed failed integrity checks")
    if any(r["provider"] != "jev" or r["engine"]["deadline_ms"] != 3000
           or r["metrics"]["errors"] for r in runs):
        raise ValueError("provider, deadline, or API error mismatch")
    summary = {
        "project": "Waxmell114514/jev-trade",
        "source_commit": runs[0]["commit"],
        "note": "Independent two-hour L2 windows; position and capital reset in each window. Summed P&L is diagnostic, not a continuous tradable equity curve.",
        "windows": [{"start": r["feed"]["start"], "end": r["feed"]["end"],
                     "rows": r["feed"]["rows"], "metrics": {k: r["metrics"][k] for k in NUMERIC},
                     "api_retries": r.get("api_retries", 0)} for r in runs],
        "totals": {k: sum(r["metrics"][k] for r in runs) for k in NUMERIC},
        "baselines_net_pnl": {name: sum(r["baselines"][name]["net_pnl"] for r in runs)
                              for name in runs[0]["baselines"]},
    }
    payload = json.dumps(summary, indent=2)
    if args.output:
        args.output.write_text(payload)
    print(payload)


if __name__ == "__main__":
    main()
