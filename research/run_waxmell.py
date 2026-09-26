"""Run the pinned jev-trade engine on an observed warehouse L2 CSV.

The upstream CSV CLI hardcodes ``reconstructed_book=True``. This thin runner
uses the same engine, policy, execution, and baselines with that flag set to
False for a feed built from actual L2 snapshots and deltas.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path


def _safe(value):
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class RetryingClient:
    """Retry transient API failures while charging all retry delay to latency."""

    def __init__(self, base, attempts, transient, permanent):
        self.base = base
        self.provider = base.provider
        self.model = base.model
        self.attempts = attempts
        self.transient = transient
        self.permanent = permanent
        self.retries = 0

    def evaluate(self, state):
        started = time.perf_counter()
        for attempt in range(self.attempts):
            try:
                response = self.base.evaluate(state)
                return replace(response, latency_ms=(time.perf_counter() - started) * 1000)
            except self.permanent:
                raise
            except self.transient:
                if attempt + 1 == self.attempts:
                    raise
                self.retries += 1
                time.sleep(min(2 ** attempt, 30))
        raise RuntimeError("unreachable retry loop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--feed-meta", type=Path, required=True)
    parser.add_argument("--provider", choices=("mock", "jev"), required=True)
    parser.add_argument("--deadline-ms", type=float, default=400)
    parser.add_argument("--decide-every", type=int, default=8)
    parser.add_argument("--fee-bps", type=float, default=1.0)
    parser.add_argument("--max-units", type=float, default=0.1)
    parser.add_argument("--horizon", type=int, default=8)
    parser.add_argument("--api-attempts", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.api_attempts < 1:
        parser.error("api-attempts must be positive")

    sys.path.insert(0, str(args.project.resolve()))
    from jevtrade.baselines import registry, run_rule
    from jevtrade.engine import EngineConfig, run
    from jevtrade.execution import ExecutionConfig
    from jevtrade.feed import CsvReplayFeed
    from jevtrade.jev.client import JevAuthError, JevError, JevProtocolError, JevValidationError, resolve_client
    from jevtrade.metrics import evaluate
    from jevtrade.policy import PolicyConfig

    feed = CsvReplayFeed(args.csv)
    ticks = list(feed)
    if any(b.ts - a.ts != feed.interval_ms / 1000 for a, b in zip(ticks, ticks[1:])):
        raise ValueError("feed has a time gap or duplicate tick")
    policy = PolicyConfig(max_units=args.max_units)
    execution = ExecutionConfig(taker_fee_bps=args.fee_bps)
    engine = EngineConfig(
        decide_every=args.decide_every, deadline_ms=args.deadline_ms,
        horizon_ticks=args.horizon, reconstructed_book=False,
    )
    client = resolve_client(args.provider)
    if args.provider == "jev" and args.api_attempts > 1:
        client = RetryingClient(client, args.api_attempts, (JevError, OSError),
                                (JevAuthError, JevValidationError, JevProtocolError))
    result = run(ticks, client, policy=policy, execution=execution,
                 engine=engine, symbol=feed.symbol, interval_ms=feed.interval_ms)
    capital = args.max_units * result.mids[0] if result.mids else None
    metrics = evaluate(result, horizon_ticks=args.horizon, capital=capital)
    baseline_metrics = {}
    for name, signal in registry().items():
        baseline = run_rule(ticks, signal, name=name, policy=policy,
                            execution=execution, engine=engine,
                            symbol=feed.symbol, interval_ms=feed.interval_ms)
        baseline_metrics[name] = asdict(evaluate(baseline, horizon_ticks=args.horizon, capital=capital))

    payload = {
        "project": "Waxmell114514/jev-trade", "commit": args.commit,
        "feed": json.loads(args.feed_meta.read_text()),
        "provider": args.provider, "model": result.model,
        "api_retries": getattr(client, "retries", 0),
        "engine": asdict(engine), "policy": asdict(policy), "execution": asdict(execution),
        "metrics": asdict(metrics), "baselines": baseline_metrics,
        "decisions": [asdict(d) for d in result.decisions],
        "fills": [asdict(f) for f in result.fills],
        "equity_curve": result.equity_curve,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(_safe(payload), indent=2))
    print(json.dumps({"project": payload["project"], "provider": args.provider,
                      "model": result.model, "metrics": _safe(asdict(metrics)),
                      "baselines": {k: _safe(v) for k, v in baseline_metrics.items()}}, indent=2))


if __name__ == "__main__":
    main()
