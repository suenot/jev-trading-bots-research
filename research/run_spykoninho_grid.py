"""Replay the pinned upstream trend core across a prespecified 15-pair warehouse panel."""

from __future__ import annotations

import json
import hashlib
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path("/mnt/third/jev-bots")
RESULTS = ROOT / "results" / "spykoninho_grid_15"
COVERAGE = ROOT / "results" / "coverage_15_3y.json"
COMMIT = "8d36bd257eec204fe6749b277a49e903b368b594"
BASES = "BTC ETH SOL BNB XRP ADA DOGE AVAX LINK LTC DOT ATOM TRX BCH UNI".split()
BASKET = "SOL BNB LINK DOT TRX BCH UNI".split()
BEGIN = datetime(2023, 2, 1, tzinfo=timezone.utc)
END = datetime(2026, 3, 1, tzinfo=timezone.utc)
BAR = timedelta(hours=4)
MINUTE = timedelta(minutes=1)
MIN_BARS = 800


def when(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def align_up(value: datetime) -> datetime:
    remainder = int(value.timestamp()) % int(BAR.total_seconds())
    return value if remainder == 0 else value + timedelta(seconds=int(BAR.total_seconds()) - remainder)


def align_down(value: datetime) -> datetime:
    return value - timedelta(seconds=int(value.timestamp()) % int(BAR.total_seconds()))


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def intervals(item: dict) -> list[tuple[datetime, datetime]]:
    start = max(BEGIN, when(item["first"]))
    last_exclusive = min(END, when(item["last"]) + MINUTE)
    candidates = []
    for gap in item["gaps"]:
        missing_start = when(gap["after_utc"]) + MINUTE
        missing_end = when(gap["before_utc"])
        candidates.append((start, missing_start))
        start = missing_end
    candidates.append((start, last_exclusive))
    return [(align_up(a), align_down(b)) for a, b in candidates
            if (align_down(b) - align_up(a)) >= MIN_BARS * BAR]


def run(command: list[str], log: Path, env: dict[str, str] | None = None) -> None:
    with log.open("w") as stream:
        subprocess.run(command, cwd=ROOT / "research", env=env, stdout=stream,
                       stderr=subprocess.STDOUT, check=True)


def main() -> None:
    coverage = json.loads(COVERAGE.read_text())["symbols"]
    if set(coverage) != {base + "USDT" for base in BASES}:
        raise ValueError("coverage universe differs from the fixed pair list")
    manifest = json.loads((ROOT / "research" / "spykoninho_source_manifest.json").read_text())
    if manifest["source_commit"] != COMMIT:
        raise ValueError("source manifest commit differs from pinned commit")
    source = ROOT / "projects" / "spykoninho__trading-bot-jev"
    for relative, expected in manifest["sha256"].items():
        actual = hashlib.sha256((source / relative).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"upstream source hash differs: {relative}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    cases = []
    for base in BASES:
        item = coverage[base + "USDT"]
        if item["duplicates"] or item["reversals"]:
            raise ValueError(f"{base}: invalid timestamp order")
        for number, (start, end) in enumerate(intervals(item), 1):
            cases.append({"name": f"{base.lower()}_{number}", "bases": [base],
                          "start": iso(start), "end": iso(end),
                          "bars": int((end - start) / BAR)})
    cases.append({"name": "basket_7", "bases": BASKET,
                  "start": "2023-03-01T00:00:00Z", "end": iso(END),
                  "bars": int((END - datetime(2023, 3, 1, tzinfo=timezone.utc)) / BAR)})
    (RESULTS / "plan.json").write_text(json.dumps({
        "source_commit": COMMIT, "universe": BASES,
        "period": [iso(BEGIN), iso(END)], "minimum_bars": MIN_BARS,
        "segmentation": "Real missing minutes truncate to complete UTC 4h bars; capital resets at every data gap.",
        "modes": {"base": "0.05% fee and 4 bps slippage per side, next 4h open",
                  "stress": "0.1% fee and 10 bps slippage per side, next 4h open",
                  "delay_1m": "Base costs, execution at the open one minute after the 4h boundary"},
        "cases": cases,
    }, indent=2))
    journal = RESULTS / "progress.jsonl"
    for case in cases:
        name = case["name"]
        for mode, fee, slip, delay in (("base", "0.0005", "4", 0),
                                      ("stress", "0.001", "10", 0),
                                      ("delay_1m", "0.0005", "4", 1)):
            candle_name = f"{name}.delay1.candles.json" if delay else f"{name}.candles.json"
            candle_file = RESULTS / candle_name
            if not candle_file.exists():
                run(["python3", str(ROOT / "research" / "export_4h_candles.py"),
                     "--bases", ",".join(case["bases"]), "--start", case["start"],
                     "--end", case["end"], "--execution-delay-minutes", str(delay),
                     "--output", str(candle_file)], RESULTS / f"{name}.delay{delay}.export.log")
            output = RESULTS / f"{name}.{mode}.json"
            if output.exists():
                continue
            docker = ["docker", "run", "--rm", "-v", f"{ROOT}:/work", "-w", "/work/research",
                      "-e", "QUOTE=USDT", "-e", f"BASES={','.join(case['bases'])}",
                      "-e", f"FEE={fee}", "-e", f"SLIPPAGE_BPS={slip}", "node:24-alpine",
                      "sh", "-lc", "./node_modules/.bin/tsx run_spykoninho.ts "
                      f"/work/results/spykoninho_grid_15/{candle_name} "
                      f"/work/results/spykoninho_grid_15/{name}.{mode}.json {COMMIT}"]
            run(docker, RESULTS / f"{name}.{mode}.log")
            payload = json.loads(output.read_text())
            if payload["four_hour_bars_per_symbol"] != case["bars"]:
                raise ValueError(f"{name}: exported bar count changed")
            with journal.open("a") as stream:
                stream.write(json.dumps({"name": name, "mode": mode,
                    "return": payload["stats"]["strategy"]["return"],
                    "hold": payload["stats"]["hold"]["return"],
                    "drawdown": payload["stats"]["strategy"]["drawdown"],
                    "evaluation_start": payload["evaluation_start"],
                    "evaluation_end": payload["evaluation_end"]}) + "\n")
    summary = []
    for case in cases:
        row = {**case}
        for mode in ("base", "stress", "delay_1m"):
            data = json.loads((RESULTS / f"{case['name']}.{mode}.json").read_text())
            row[mode] = {"strategy": data["stats"]["strategy"],
                         "hold": data["stats"]["hold"], "closed": data["stats"]["closed"],
                         "fees": data["stats"]["fees"], "annual": data["annual"],
                         "evaluation_start": data["evaluation_start"],
                         "evaluation_end": data["evaluation_end"]}
        summary.append(row)
    (RESULTS / "summary.json").write_text(json.dumps({"source_commit": COMMIT,
        "universe": BASES, "cases": summary}, indent=2))
    print(json.dumps({"cases": len(summary), "runs": len(summary) * 3,
                      "output": str(RESULTS / "summary.json")}))


if __name__ == "__main__":
    main()
