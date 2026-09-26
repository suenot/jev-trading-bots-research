"""Summarize a completed crypto adaptation with a causal online-frequency baseline."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


CLASSES = ("flat", "up", "down")


def score(records):
    if not records:
        raise ValueError("no records")
    correct = sum(r["forecast"]["prediction"] == r["actual"] for r in records)
    brier = sum(sum((r["forecast"]["probabilities"][c] - (r["actual"] == c)) ** 2
                    for c in CLASSES) for r in records) / len(records)
    counts = Counter(r["actual"] for r in records)
    return {"n": len(records), "accuracy": correct / len(records), "brier": brier,
            "actual_counts": {c: counts[c] for c in CLASSES}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.loads(args.result.read_text())
    records = sorted(result["records"], key=lambda item: item["as_of"])
    seen = Counter()
    baseline_correct = 0
    baseline_brier = 0.0
    for record in records:
        prediction = max(CLASSES, key=lambda c: seen[c])
        probabilities = {c: (seen[c] + 1) / (sum(seen.values()) + 3) for c in CLASSES}
        baseline_correct += prediction == record["actual"]
        baseline_brier += sum((probabilities[c] - (record["actual"] == c)) ** 2 for c in CLASSES)
        seen[record["actual"]] += 1
    years = defaultdict(list)
    for record in records:
        years[record["as_of"][:4]].append(record)
    summary = {
        "project": result["project"], "source_commit": result["commit"],
        "first_as_of": records[0]["as_of"], "last_as_of": records[-1]["as_of"],
        "coverage": result["window"], "jev": score(records),
        "models": sorted({record["model"] for record in records}),
        "online_frequency_baseline": {
            "method": "Before each prediction, choose the most frequent class observed in earlier evaluated days; Laplace-smoothed past frequencies for Brier. Starts uniform.",
            "accuracy": baseline_correct / len(records),
            "brier": baseline_brier / len(records),
        },
        "uniform_brier": 2 / 3,
        "by_year": {year: score(items) for year, items in sorted(years.items())},
        "input_tokens": result["input_tokens"],
        "estimated_cost_usd": result["estimated_cost_usd"],
    }
    payload = json.dumps(summary, indent=2)
    if args.output:
        args.output.write_text(payload)
    print(payload)


if __name__ == "__main__":
    main()
